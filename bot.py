
import discord
from discord.ext import commands
from dotenv import load_dotenv
from bs4 import BeautifulSoup
import requests
import json
import os
from datetime import datetime, timezone

# 디스코드 봇 토큰 불러오기
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

SITE_URL = "https://ultrarumble.com/"

# 게임 모드 이름
MODE_NAMES = [
    "랭크 매치 · 3인 팀전",
    "일반 매치 · 3인 팀전",
    "일반 매치 · 2인 팀전",
    "일반 매치 · 솔로전"
]

# 맵 이름 한국어 표기
MAP_NAMES = {
    "U.S.J. Ver. 03": "USJ Ver. 03",
    "Neo Academia": "네오 아카데미아",
    "Chaos City Ver. 02": "카오스 시티 Ver. 02",
    "U.A. Island Ver. 02": "U.A. 아일랜드 Ver. 02"
}

intents = discord.Intents.default()


# 봇 명령어 등록
class RumbleBot(commands.Bot):

    async def setup_hook(self):
        synced = await self.tree.sync()

        print("==============================")
        print("슬래시 명령어 등록 완료!")
        print("등록된 명령어:", [command.name for command in synced])
        print("==============================")


bot = RumbleBot(
    command_prefix="!",
    intents=intents
)


# 사이트에서 최신 맵 데이터 가져오기
def get_site_map_data():

    response = requests.get(
        SITE_URL,
        timeout=20,
        headers={"User-Agent": "Mozilla/5.0"}
    )

    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")

    data_tag = soup.find("script", id="hm-data")

    if data_tag is None:
        raise ValueError("맵 데이터를 찾을 수 없습니다.")

    raw_json = data_tag.string or data_tag.get_text(strip=True)
    data = json.loads(raw_json)

    if "now" not in data or "anchor" not in data or "rings" not in data:
        raise ValueError("맵 데이터 형식이 올바르지 않습니다.")

    if len(data["rings"]) < 4:
        raise ValueError("게임 모드 데이터가 부족합니다.")

    return data


# 맵 이름 한국어로 변환
def get_korean_map_name(name):

    return MAP_NAMES.get(name, name)



# 현재 맵과 다음 맵 계산
def calculate_rotation(ring, anchor, site_now):

    rows = ring.get("rows", [])
    total_seconds = int(ring.get("total", 0)) * 60

    if not rows or total_seconds <= 0:
        raise ValueError("맵 순환 정보를 확인할 수 없습니다.")

    elapsed = (int(site_now) - int(anchor)) % total_seconds

    passed_seconds = 0

    for index, row in enumerate(rows):

        duration = int(row["minutes"]) * 60

        if elapsed < passed_seconds + duration:

            next_map = rows[(index + 1) % len(rows)]

            # 다음 맵으로 변경되는 시각 계산
            remaining_seconds = passed_seconds + duration - elapsed
            change_at = int(site_now) + remaining_seconds

            return {
                "current": row,
                "next": next_map,
                "change_at": change_at
            }

        passed_seconds += duration

    raise ValueError("현재 맵을 계산할 수 없습니다.")



# 랭크 U.A. 아일랜드 시간 계산
def calculate_next_ua_time(ring, anchor, site_now):

    rows = ring.get("rows", [])
    total_seconds = int(ring.get("total", 0)) * 60

    if not rows or total_seconds <= 0:
        raise ValueError("맵 순환 정보를 확인할 수 없습니다.")

    elapsed = (int(site_now) - int(anchor)) % total_seconds

    passed_seconds = 0
    candidates = []

    for row in rows:
        duration = int(row["minutes"]) * 60

        start_offset = passed_seconds
        end_offset = passed_seconds + duration

        if row["name"] == "U.A. Island Ver. 02":

            # 현재 U.A. 아일랜드가 진행 중인지 확인
            if start_offset <= elapsed < end_offset:
                return (int(site_now) // 3600) * 3600

            # 다음 U.A. 아일랜드 시작까지 남은 시간
            remaining = (start_offset - elapsed) % total_seconds

            if remaining == 0:
                remaining = total_seconds

            candidates.append(remaining)

        passed_seconds += duration

    if not candidates:
        raise ValueError("U.A. 아일랜드 맵을 찾을 수 없습니다.")

    return int(site_now) + min(candidates)



# 맵 정보 임베드 만들기
def make_embed(data, mode_index):

    ring = data["rings"][mode_index]

    info = calculate_rotation(
        ring,
        data["anchor"],
        data["now"]
    )

    current_map = info["current"]
    next_map = info["next"]

    current_name = get_korean_map_name(current_map["name"])
    next_name = get_korean_map_name(next_map["name"])

    embed = discord.Embed(
        title=f"🎮 {MODE_NAMES[mode_index]}",
        description=(
            f"## 🗺️ 현재 맵\n"
            f"# {current_name}\n\n"
            f"**🕒 맵 변경 예정:** <t:{info['change_at']}:t>"
        ),
        color=discord.Color.from_rgb(255, 210, 1),
        url=SITE_URL
    )

    # 현재 맵 이미지
    image_path = current_map.get("image")

    if image_path:

        if image_path.startswith("http"):
            image_url = image_path
        else:
            image_url = f"https://ultrarumble.com{image_path}"

        embed.set_thumbnail(url=image_url)

    # 다음 맵 이름만 표시
    embed.add_field(
        name="⏭️ 다음 맵",
        value=next_name,
        inline=False
    )

    embed.set_footer(
        text="MY HERO ULTRA RUMBLE MAP BOT"
    )

    return embed


# 시즌 종료까지 남은 시간 명령어
@bot.tree.command(
    name="시즌",
    description="현재 시즌 종료까지 남은 시간을 확인합니다."
)
async def season_command(interaction: discord.Interaction):

    await interaction.response.defer()

    try:

        # 사이트에서 최신 데이터 가져오기
        data = get_site_map_data()

        if "seasonEnd" not in data:
            raise ValueError("시즌 종료 정보를 찾을 수 없습니다.")

        # 현재 시각과 시즌 종료 시각 계산
        now = int(datetime.now(timezone.utc).timestamp())
        season_end = int(data["seasonEnd"])

        remaining = season_end - now

        if remaining <= 0:
            await interaction.followup.send(
                "🏆 현재 시즌이 종료되었습니다!"
            )
            return

        # 남은 날짜와 시간 계산
        days, remainder = divmod(remaining, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes = remainder // 60

        embed = discord.Embed(
            title="🏆 MY HERO ULTRA RUMBLE",
            description=(
                "## 시즌 종료까지\n"
                f"# {days}일 {hours}시간 {minutes}분\n\n"
                f"**종료 예정:** <t:{season_end}:F>"
            ),
            color=discord.Color.from_rgb(255, 210, 1),
            url=SITE_URL
        )

        embed.set_footer(
            text="MY HERO ULTRA RUMBLE SEASON"
        )

        await interaction.followup.send(embed=embed)

    except Exception as error:

        print("시즌 정보 오류:", error)

        await interaction.followup.send(
            "시즌 정보를 가져오지 못했어. 잠시 후 다시 시도해 줘!",
            ephemeral=True
        )



# 봇 접속 완료
@bot.event
async def on_ready():

    print("==============================")
    print("롬블봇 접속 성공!")
    print(f"봇 이름: {bot.user}")
    print("==============================")


# 랭크 명령어
@bot.tree.command(
    name="랭크",
    description="랭크 매치의 현재 맵과 다음 맵을 확인합니다."
)
async def rank_command(interaction: discord.Interaction):

    await interaction.response.defer()

    try:

        data = get_site_map_data()
        embed = make_embed(data, 0)

        await interaction.followup.send(embed=embed)

    except Exception as error:

        print("랭크 맵 정보 오류:", error)

        await interaction.followup.send(
            "랭크 맵 정보를 가져오지 못했어. 잠시 후 다시 시도해 줘!",
            ephemeral=True
        )


# 일반 게임 명령어
@bot.tree.command(
    name="일겜",
    description="일반 매치 3인 팀전과 2인 팀전의 맵을 확인합니다."
)
async def unranked_command(interaction: discord.Interaction):

    await interaction.response.defer()

    try:

        data = get_site_map_data()

        embed_3p = make_embed(data, 1)
        embed_2p = make_embed(data, 2)

        await interaction.followup.send(
            embeds=[embed_3p, embed_2p]
        )

    except Exception as error:

        print("일반 게임 맵 정보 오류:", error)

        await interaction.followup.send(
            "일반 게임 맵 정보를 가져오지 못했어. 잠시 후 다시 시도해 줘!",
            ephemeral=True
        )


# 솔로 게임 명령어
@bot.tree.command(
    name="솔겜",
    description="솔로 매치의 현재 맵과 다음 맵을 확인합니다."
)
async def solo_command(interaction: discord.Interaction):

    await interaction.response.defer()

    try:

        data = get_site_map_data()
        embed = make_embed(data, 3)

        await interaction.followup.send(embed=embed)

    except Exception as error:

        print("솔로 맵 정보 오류:", error)

        await interaction.followup.send(
            "솔로 맵 정보를 가져오지 못했어. 잠시 후 다시 시도해 줘!",
            ephemeral=True
        )



# 랭크 U.A. 아일랜드 로테이션 명령어
@bot.tree.command(
    name="유에이",
    description="랭크 매치의 다음 U.A. 아일랜드 로테이션 시간을 확인합니다."
)
async def ua_command(interaction: discord.Interaction):

    await interaction.response.defer()

    try:

        # 최신 맵 정보 가져오기
        data = get_site_map_data()

        # 랭크 매치 데이터만 사용
        ring = data["rings"][0]

        ua_time = calculate_next_ua_time(
            ring,
            data["anchor"],
            data["now"]
        )

        # 다음 U.A. 아일랜드 예정 시간은 5시간 뒤
        next_ua_time = ua_time + (6 * 60 * 60)

        # U.A. 아일랜드 맵 이미지 찾기
        ua_row = next(
            (
                row for row in ring["rows"]
                if row["name"] == "U.A. Island Ver. 02"
            ),
            None
        )

        embed = discord.Embed(
            title="🏫 U.A. 아일랜드 · 랭크 매치",
            description=(
                "**예정 시간:**\n"
                f"# <t:{ua_time}:t>\n"
                "**그 다음 예정 시간:**\n"
                f"<t:{next_ua_time}:t>"
            ),
            color=discord.Color.from_rgb(255, 210, 1),
            url=SITE_URL
        )

        # U.A. 아일랜드 맵 썸네일
        embed.set_thumbnail(
            url="https://jp.ultrarumble.com/assets/stage/T_ui_CsutomMatch_GameModePopup_Thumb_S_st02_ver2.png"
        )

        embed.set_footer(
            text="MY HERO ULTRA RUMBLE MAP BOT"
        )

        await interaction.followup.send(embed=embed)

    except Exception as error:

        print("U.A. 로테이션 정보 오류:", error)

        await interaction.followup.send(
            "U.A. 로테이션 정보를 가져오지 못했어. 잠시 후 다시 시도해 줘!",
            ephemeral=True
        )


# 봇 실행
if not TOKEN:
    raise ValueError(
        ".env 파일에서 DISCORD_TOKEN을 찾을 수 없습니다."
    )

bot.run(TOKEN)
