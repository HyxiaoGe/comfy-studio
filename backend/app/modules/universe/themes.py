from __future__ import annotations

import json
import random
import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.egress_guard import assert_url_allowed_for_mode

DEFAULT_NEGATIVE_PROMPT = (
    "cartoon, anime, 3d render, cgi, plastic skin, doll, illustration, watermark, text, logo, "
    "signature, blurry face, sunglasses, visor covering eyes, mask covering face, "
    "helmet visor down opaque, hands covering face, hair covering eyes, extreme side profile, "
    "back of head, multiple people, crowd, two heads, deformed, cross-eyed, bad anatomy, disfigured"
)

UNIVERSE_THEMES: list[dict[str, Any]] = [
    {
        "id": "hk_90s_cinema",
        "title": "重庆森林 1994",
        "subtitle": "王家卫港风霓虹 · 35mm 雨夜胶片剧照",
        "category": "电影剧照",
        "badge": "港风经典",
        "accent": "from-emerald-500/25 to-amber-500/20 border-emerald-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "cinematic 1990s Wong Kar-wai Hong Kong movie still, medium close-up shot of a solo "
            "young East Asian woman in a vintage black leather jacket leaning by a rain-streaked "
            "neon diner window at night, looking toward camera at a gentle three-quarter angle, "
            "moody emerald green and warm amber neon reflections on skin, 35mm Kodak Vision3 film"
            " grain, anamorphic bokeh, clear unobstructed face"
        ),
        "prompt_male": (
            "cinematic 1990s Wong Kar-wai Hong Kong movie still, medium close-up shot of a solo "
            "young East Asian man in a retro trench coat and white shirt leaning by a rain-"
            "streaked neon diner window at night, looking toward camera at a gentle three-quarter"
            " angle, moody emerald green and warm amber neon reflections on skin, 35mm Kodak "
            "Vision3 film grain, anamorphic bokeh, clear unobstructed face"
        ),
        "subtitles": [
            {
                "zh": "不知道从什么时候开始，在什么东西上面都有个日期。",
                "en": "Somehow, everything started coming with an expiration date.",
            },
            {
                "zh": "每天你都有机会和很多人擦身而过，有些人可能会变成朋友。",
                "en": "Every day we brush past so many strangers in the neon rain.",
            },
            {
                "zh": "其实了解一个人并不代表什么，人是会变的。",
                "en": "Knowing someone doesn't mean much. People change.",
            },
        ],
    },
    {
        "id": "imperial_throne",
        "title": "太和殿早朝登基",
        "subtitle": "重工金线龙袍凤冠 · 紫禁城晨光反差大片",
        "category": "荒诞反差",
        "badge": "高反差爽感",
        "accent": "from-amber-500/25 to-rose-500/20 border-amber-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "epic historical cinema film still, medium shot of a solo regal East Asian empress "
            "sitting on an ornate carved golden dragon throne inside the Forbidden City palace "
            "hall, wearing intricate imperial crimson and gold embroidered phoenix robes, facing "
            "camera with calm supreme authority, dramatic golden morning sunbeams through incense"
            " smoke, ARRI Alexa 65mm, ultra detailed, clear face"
        ),
        "prompt_male": (
            "epic historical cinema film still, medium shot of a solo regal East Asian emperor "
            "sitting on an ornate carved golden dragon throne inside the Forbidden City palace "
            "hall, wearing intricate imperial golden yellow embroidered dragon robes, facing "
            "camera with calm supreme authority, dramatic golden morning sunbeams through incense"
            " smoke, ARRI Alexa 65mm, ultra detailed, clear face"
        ),
        "subtitles": [
            {
                "zh": "众爱卿平身，今天这个需求朕不想再改第三版了。",
                "en": "Rise, my ministers. There shall be no third revision today.",
            },
            {
                "zh": "传朕旨意，把周一从日历上永久废除。",
                "en": "By Imperial Decree, Mondays are hereby abolished forever.",
            },
            {
                "zh": "这江山如此多娇，竟然还要早起开晨会。",
                "en": "All this empire, yet still an 8 a.m. stand-up meeting.",
            },
        ],
    },
    {
        "id": "nasa_moonwalk",
        "title": "阿波罗月球自拍",
        "subtitle": "NASA 舱外航天服高透面罩 · 背后蓝色地球升起",
        "category": "奇幻穿越",
        "badge": "星际大片",
        "accent": "from-sky-500/25 to-indigo-500/20 border-sky-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "IMAX space movie still, Interstellar aesthetic, medium close-up of a solo female "
            "astronaut on the grey lunar surface wearing a detailed white NASA EVA spacesuit with"
            " crystal-clear transparent open glass helmet visor, face completely visible and "
            "illuminated by soft internal helmet LEDs, looking at camera, glowing blue Earth "
            "rising in pitch-black starry sky behind, Hasselblad medium format"
        ),
        "prompt_male": (
            "IMAX space movie still, Interstellar aesthetic, medium close-up of a solo male "
            "astronaut on the grey lunar surface wearing a detailed white NASA EVA spacesuit with"
            " crystal-clear transparent open glass helmet visor, face completely visible and "
            "illuminated by soft internal helmet LEDs, looking at camera, glowing blue Earth "
            "rising in pitch-black starry sky behind, Hasselblad medium format"
        ),
        "subtitles": [
            {
                "zh": "休斯顿，我好像忘了在起飞前关掉家里的空调。",
                "en": "Houston, I think I left the air conditioner on back home.",
            },
            {
                "zh": "月球上信号太差，工作群的消息我就先不回了。",
                "en": "Signal is terrible on the Moon. Muting Slack for now.",
            },
            {
                "zh": "回头看那颗蓝色玻璃球，所有的烦恼都像尘埃一样小。",
                "en": "Looking back at that pale blue dot, every worry feels tiny.",
            },
        ],
    },
    {
        "id": "cyberpunk_runner",
        "title": "夜之城 2077 黑客",
        "subtitle": "机能发光高领战衣 · 全息霓虹雨夜特工",
        "category": "奇幻穿越",
        "badge": "赛博科幻",
        "accent": "from-fuchsia-500/25 to-cyan-500/20 border-fuchsia-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "cinematic Blade Runner 2049 movie frame, medium close-up portrait of a solo East "
            "Asian female cyberpunk netrunner standing on a rain-slicked futuristic rooftop, "
            "wearing a sleek dark techwear high-collar jacket with subtle glowing cyan collar "
            "trim, looking directly at camera, magenta and electric blue hologram bokeh city "
            "skyline behind, realistic wet skin texture, clear unobstructed face"
        ),
        "prompt_male": (
            "cinematic Blade Runner 2049 movie frame, medium close-up portrait of a solo East "
            "Asian male cyberpunk netrunner standing on a rain-slicked futuristic rooftop, "
            "wearing a sleek dark techwear high-collar jacket with subtle glowing cyan collar "
            "trim, looking directly at camera, magenta and electric blue hologram bokeh city "
            "skyline behind, realistic wet skin texture, clear unobstructed face"
        ),
        "subtitles": [
            {
                "zh": "醒醒吧武士，我们还有一座城市的防火墙要攻破。",
                "en": "Wake up, samurai. We have a mainframe to burn.",
            },
            {
                "zh": "在夜之城，唯一不能被篡改的数据就是记忆。",
                "en": "In Night City, memory is the only unhackable code.",
            },
        ],
    },
    {
        "id": "wuxia_bamboo",
        "title": "卧虎藏龙 · 竹林剑客",
        "subtitle": "烟雨青竹冷雾 · 执剑孤傲东方武侠剧照",
        "category": "电影剧照",
        "badge": "东方美学",
        "accent": "from-teal-500/25 to-emerald-500/20 border-teal-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "Ang Lee wuxia cinema masterpiece still, medium shot of a solo East Asian swordswoman"
            " in flowing ivory and slate-blue traditional silk martial arts robes standing in a "
            "misty green bamboo forest in light rain, holding an ancientjian sword hilt, hair "
            "tied back neatly with stray wisps, looking at camera with serene fierce eyes, soft "
            "atmospheric fog, 35mm cinema lens, clear unobstructed face"
        ),
        "prompt_male": (
            "Ang Lee wuxia cinema masterpiece still, medium shot of a solo East Asian swordsman "
            "in flowing charcoal and indigo traditional linen martial arts robes standing in a "
            "misty green bamboo forest in light rain, holding an ancient sword hilt, neat topknot"
            " hair, looking at camera with calm resolute eyes, soft atmospheric fog, 35mm cinema "
            "lens, clear unobstructed face"
        ),
        "subtitles": [
            {
                "zh": "江湖路远，这一剑下去，恩怨就两清了。",
                "en": "The jianghu is vast. One strike settles every debt.",
            },
            {
                "zh": "把手握紧，里面什么也没有；把手松开，你拥有的是一切。",
                "en": "Clench your fist and hold nothing; open it and possess everything.",
            },
        ],
    },
    {
        "id": "western_outlaw",
        "title": "荒野大镖客 1899",
        "subtitle": "麂皮风衣牛仔帽 · 落日边陲小镇赏金猎人",
        "category": "电影剧照",
        "badge": "西部史诗",
        "accent": "from-orange-500/25 to-amber-600/20 border-orange-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "cinematic Red Dead Redemption Sergio Leone western film still, waist-up portrait of "
            "a solo female frontier gunslinger wearing a weathered brown leather cowboy hat "
            "tilted up so entire face is brightly lit, distressed suede duster coat and bandana "
            "around neck, standing on a dusty wooden saloon porch at golden sunset, warm rim "
            "lighting, 35mm anamorphic lens, clear face"
        ),
        "prompt_male": (
            "cinematic Red Dead Redemption Sergio Leone western film still, waist-up portrait of "
            "a solo male frontier gunslinger wearing a weathered brown leather cowboy hat tilted "
            "up so entire face is brightly lit, distressed suede duster coat and bandana around "
            "neck, standing on a dusty wooden saloon porch at golden sunset, warm rim lighting, "
            "35mm anamorphic lens, clear face"
        ),
        "subtitles": [
            {
                "zh": "在这片西部荒野，我的规矩就是唯一的法律。",
                "en": "Out here on the frontier, we make our own luck.",
            },
            {
                "zh": "酒保，来一杯威士忌，账记在镇长头上。",
                "en": "One whiskey, barkeep. Put it on the sheriff's tab.",
            },
        ],
    },
    {
        "id": "renaissance_oil",
        "title": "卢浮宫古典皇室肖像",
        "subtitle": "18世纪丝绒金线礼服 · 伦勃朗暗调博物馆油画",
        "category": "艺术典藏",
        "badge": "跨次元油画",
        "accent": "from-yellow-600/25 to-stone-500/20 border-yellow-500/40",
        "default_aspect": "portrait",
        "prompt_female": (
            "18th century royal museum portrait photograph in Rembrandt chiaroscuro lighting "
            "style, waist-up solo noblewoman wearing an opulent burgundy velvet gown embroidered "
            "with gold filigree and pearls, poised aristocratic posture facing camera directly, "
            "warm dramatic oil-painting lighting against a dark classical canvas backdrop, rich "
            "fine art texture, clear symmetrical face"
        ),
        "prompt_male": (
            "18th century royal museum portrait photograph in Rembrandt chiaroscuro lighting "
            "style, waist-up solo nobleman wearing an opulent navy and gold brocade royal "
            "military coat with velvet collar, poised aristocratic posture facing camera "
            "directly, warm dramatic oil-painting lighting against a dark classical canvas "
            "backdrop, rich fine art texture, clear symmetrical face"
        ),
        "subtitles": [
            {
                "zh": "画师，把本公爵的黑眼圈稍微修饰掉一点。",
                "en": "Painter, kindly retouch my dark circles for posterity.",
            },
            {
                "zh": "三百年后的人们看到这幅画，应该猜不到我刚才在吃外卖。",
                "en": "Three centuries hence, none shall suspect I just ordered takeout.",
            },
        ],
    },
    {
        "id": "magic_academy",
        "title": "霍格沃茨烛光礼堂",
        "subtitle": "黑金学院巫师长袍 · 悬浮烛海与发光魔杖",
        "category": "奇幻穿越",
        "badge": "魔法世界",
        "accent": "from-violet-500/25 to-indigo-500/20 border-violet-500/40",
        "default_aspect": "portrait",
        "prompt_female": (
            "cinematic fantasy wizard school movie still, medium portrait of a solo young wizard "
            "student woman wearing black and gold academic wizard robes, white collar shirt and "
            "striped tie, holding a warmly glowing wooden magic wand, standing inside a grand "
            "Gothic hall with hundreds of floating candles in background bokeh, warm magical "
            "golden key light on clear face, 50mm f/1.8"
        ),
        "prompt_male": (
            "cinematic fantasy wizard school movie still, medium portrait of a solo young wizard "
            "student man wearing black and gold academic wizard robes, white collar shirt and "
            "striped tie, holding a warmly glowing wooden magic wand, standing inside a grand "
            "Gothic hall with hundreds of floating candles in background bokeh, warm magical "
            "golden key light on clear face, 50mm f/1.8"
        ),
        "subtitles": [
            {
                "zh": "除你武器——顺便把明天的闹钟也一并变没吧。",
                "en": "Expelliarmus — and vanish tomorrow morning's alarm while we're at it.",
            },
            {
                "zh": "分院帽犹豫了五分钟，问我是不是走错片场了。",
                "en": "The Sorting Hat hesitated for five minutes before sighing.",
            },
        ],
    },
    {
        "id": "detective_noir",
        "title": "贝克街 221B 雾夜神探",
        "subtitle": "维多利亚格纹猎装 · 伦敦煤气路灯悬疑剧照",
        "category": "电影剧照",
        "badge": "悬疑电影",
        "accent": "from-slate-500/30 to-amber-500/15 border-slate-400/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "Sherlock Holmes Guy Ritchie Victorian mystery cinema still, medium close-up of a "
            "solo brilliant female detective in a tailored tweed Ulster overcoat and scarf on a "
            "foggy cobblestone London street at night, holding a brass pocket watch, warm "
            "gaslight illuminating her clear observant face, misty blue night bokeh, 35mm cinema "
            "photography"
        ),
        "prompt_male": (
            "Sherlock Holmes Guy Ritchie Victorian mystery cinema still, medium close-up of a "
            "solo brilliant male detective in a tailored tweed Ulster overcoat and scarf on a "
            "foggy cobblestone London street at night, holding a brass pocket watch, warm "
            "gaslight illuminating his clear observant face, misty blue night bokeh, 35mm cinema "
            "photography"
        ),
        "subtitles": [
            {
                "zh": "排除所有不可能之后，剩下的再离谱也是真相。",
                "en": "Once you eliminate the impossible, whatever remains must be the truth.",
            },
            {
                "zh": "华生，真相已经很明显了——冰箱里的布丁就是你偷吃的。",
                "en": "Elementary, my dear friend. You ate the last pudding.",
            },
        ],
    },
    {
        "id": "summer_fireworks",
        "title": "镰仓夏夜花火大会",
        "subtitle": "传统和风浴衣 · 漫天绚烂烟火映面胶片感",
        "category": "艺术典藏",
        "badge": "日系清透",
        "accent": "from-rose-500/25 to-indigo-500/20 border-rose-400/40",
        "default_aspect": "portrait",
        "prompt_female": (
            "Hirokazu Kore-eda Japanese cinema portrait still, medium close-up of a solo young "
            "East Asian woman wearing an elegant navy floral cotton summer yukata at a seaside "
            "summer festival at night, turning back to look directly at camera with a warm "
            "nostalgic smile, colorful fireworks blooming in soft night sky bokeh behind, warm "
            "sparkler glow on clear face, Fujifilm Pro 400H"
        ),
        "prompt_male": (
            "Hirokazu Kore-eda Japanese cinema portrait still, medium close-up of a solo young "
            "East Asian man wearing a classic dark indigo cotton summer yukata at a seaside "
            "summer festival at night, turning to look directly at camera with a gentle calm "
            "smile, colorful fireworks blooming in soft night sky bokeh behind, warm festival "
            "lantern glow on clear face, Fujifilm Pro 400H"
        ),
        "subtitles": [
            {
                "zh": "烟花升起的那一秒，好像整个夏天都被按下了慢放键。",
                "en": "When the fireworks bloomed, summer slowed to a single heartbeat.",
            },
            {
                "zh": "明年夏天，也一起来看海边的烟火吧。",
                "en": "Let's watch the seaside fireworks again next summer.",
            },
        ],
    },
]

_THEME_BY_ID = {t["id"]: t for t in UNIVERSE_THEMES}

_CUSTOM_ZH_SCENE_TOKENS: tuple[tuple[str, str], ...] = (
    ("宇航员", "astronaut in detailed white spacesuit with open transparent clear glass visor"),
    ("太空", "inside a futuristic spacecraft cupola overlooking Earth"),
    ("月球", "on the grey lunar surface with blue Earth in black sky"),
    ("赛博", "cyberpunk neon rain street in techwear jacket"),
    ("黑客", "futuristic hacker surrounded by holographic screens"),
    ("皇帝", "emperor in ornate golden dragon robes inside ancient palace"),
    ("女皇", "empress in crimson golden phoenix robes inside ancient palace"),
    ("龙袍", "wearing intricate golden imperial dragon robes in palace hall"),
    ("武侠", "wuxia martial artist in flowing silk robes in misty bamboo forest"),
    ("剑客", "swordsman holding ancient sword in misty mountain rain"),
    ("古风", "wearing elegant traditional Chinese hanfu in classical garden"),
    ("汉服", "wearing intricate traditional silk hanfu among lantern lights"),
    ("侦探", "Victorian detective in tweed coat on foggy gaslit street"),
    ("厨师", "Michelin head chef in crisp white chef uniform inside bustling gourmet kitchen"),
    ("医生", "doctor in white coat with stethoscope in modern bright hospital"),
    ("飞行员", "fighter jet pilot in flight jacket standing on airfield tarmac at sunset"),
    ("赛车", "Formula 1 racing driver in fireproof racing suit holding helmet under arm in pit lane"),
    ("摇滚", "rock guitarist on concert stage bathed in dramatic spotlight and smoke"),
    ("海盗", "Caribbean pirate captain in tricorn hat and leather coat on wooden ship deck"),
    ("魔法", "wizard in dark academic robes holding glowing wand in candlelit hall"),
    ("油画", "classical Rembrandt style royal portrait painting lighting in velvet attire"),
    ("牛仔", "western cowboy in leather hat and duster coat at golden sunset"),
    ("海边", "standing by turquoise ocean coast in golden hour breeze"),
    ("雪山", "in expedition parka on snowy alpine peak at sunrise"),
    ("婚礼", "in formal tailored wedding attire in sunlit floral courtyard"),
    ("红毯", "in haute couture evening attire on glamorous film festival red carpet with camera flashes"),
    ("咖啡", "in cozy knitwear inside warm sunlit vintage cafe"),
)


def get_theme_or_default(theme_id: str) -> dict[str, Any]:
    return _THEME_BY_ID.get(theme_id) or UNIVERSE_THEMES[0]


def pick_theme_subtitle(theme: dict[str, Any]) -> tuple[str, str]:
    subs = theme.get("subtitles") or []
    if not subs:
        return "", ""
    picked = random.choice(subs)
    return str(picked.get("zh", "")), str(picked.get("en", ""))


def _local_expand_custom_prompt(idea: str, gender_style: str) -> tuple[str, str, str]:
    subj = "a solo young East Asian woman" if gender_style == "female" else "a solo young East Asian man"
    fragments: list[str] = []
    for zh, en in _CUSTOM_ZH_SCENE_TOKENS:
        if zh in idea:
            fragments.append(en)

    ascii_part = re.sub(r"[^\x20-\x7E]+", " ", idea).strip()
    if ascii_part:
        fragments.append(ascii_part)

    scene_desc = ", ".join(fragments) if fragments else "in a dramatic cinematic movie scene"
    prompt = (
        f"RAW cinematic 35mm movie still, medium close-up portrait of {subj}, {scene_desc}, "
        "facing camera with clear unobstructed face, dramatic film lighting, shallow depth of field, "
        "natural skin texture, Kodak Vision3 film grain, ARRI Alexa photorealistic"
    )
    sub_zh = idea.strip()[:42]
    return prompt, sub_zh, "In another universe, anything is possible."


async def resolve_universe_prompt_and_subtitle(
    *,
    theme_id: str,
    custom_prompt: str,
    gender_style: str,
    enable_subtitle: bool,
    custom_subtitle_zh: str,
    custom_subtitle_en: str,
    network_mode: str,
) -> tuple[str, str, str, str]:
    """Return (sdxl_prompt, theme_title, final_sub_zh, final_sub_en)."""
    clean_custom = custom_prompt.strip()
    if not clean_custom:
        theme = get_theme_or_default(theme_id)
        p_key = "prompt_female" if gender_style == "female" else "prompt_male"
        sdxl_prompt = str(theme[p_key])
        if not enable_subtitle:
            return sdxl_prompt, str(theme["title"]), "", ""
        if custom_subtitle_zh.strip():
            return (
                sdxl_prompt,
                str(theme["title"]),
                custom_subtitle_zh.strip(),
                custom_subtitle_en.strip(),
            )
        zh, en = pick_theme_subtitle(theme)
        return sdxl_prompt, str(theme["title"]), zh, en

    # Custom brain-hole mode: optionally enhance with DeepSeek when online & configured
    cfg = get_settings()
    if network_mode == "online" and cfg.deepseek_api_key:
        try:
            assert_url_allowed_for_mode("https://api.deepseek.com/chat/completions", network_mode)
            gender_word = "solo East Asian woman" if gender_style == "female" else "solo East Asian man"
            sys_msg = (
                "You are a film cinematographer writing SDXL photorealistic movie-still prompts. "
                "Given a user's scene idea, output strict JSON with keys: "
                '"prompt" (English, 45-75 words, medium close-up of a '
                f"{gender_word}, face clearly visible and unobstructed looking toward camera, "
                "rich costume, lighting, 35mm cinema aesthetic), "
                '"subtitle_zh" (a witty or cinematic 1-sentence Chinese movie line under 26 chars), '
                '"subtitle_en" (matching concise English subtitle under 14 words).'
            )
            async with httpx.AsyncClient(timeout=7.5) as client:
                resp = await client.post(
                    "https://api.deepseek.com/chat/completions",
                    headers={"Authorization": f"Bearer {cfg.deepseek_api_key}"},
                    json={
                        "model": "deepseek-chat",
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": clean_custom},
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.8,
                        "max_tokens": 260,
                    },
                )
                resp.raise_for_status()
                raw_content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(raw_content)
                llm_prompt = str(parsed.get("prompt") or "").strip()
                if llm_prompt:
                    zh = (
                        custom_subtitle_zh.strip()
                        or str(parsed.get("subtitle_zh") or clean_custom[:36]).strip()
                    )
                    en = custom_subtitle_en.strip() or str(parsed.get("subtitle_en") or "").strip()
                    if not enable_subtitle:
                        zh, en = "", ""
                    return llm_prompt, f"自由脑洞 · {clean_custom[:12]}", zh, en
        except Exception:  # noqa: BLE001
            pass

    fallback_prompt, fb_zh, fb_en = _local_expand_custom_prompt(clean_custom, gender_style)
    if not enable_subtitle:
        return fallback_prompt, f"自由脑洞 · {clean_custom[:12]}", "", ""
    return (
        fallback_prompt,
        f"自由脑洞 · {clean_custom[:12]}",
        custom_subtitle_zh.strip() or fb_zh,
        custom_subtitle_en.strip() or fb_en,
    )
