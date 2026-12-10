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
    "signature, blurry face, sunglasses, mask covering face, hands covering face, multiple people, "
    "deformed, cross-eyed, bad anatomy, disfigured, overexposed"
)

KONTEXT_IDENTITY_LOCK = (
    "Strictly preserve the person's exact facial identity, facial bone structure, age, skin tone, "
    "distinctive hairstyle, hair color, eyebrows, eyes, nose, mouth, and any eyeglasses or facial "
    "hair from the reference image, while naturally adapting their outfit, body posture, and "
    "cinematic lighting to the scene."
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
            "Place the exact person from the reference image into a cinematic 1990s Wong Kar-wai "
            "Hong Kong movie still: medium close-up shot leaning by a rain-streaked neon diner "
            "glass window at night, wearing a vintage black leather jacket over a retro top, "
            "looking toward the camera with moody emerald green and warm amber neon reflections "
            f"on her face, 35mm Kodak Vision3 film grain, anamorphic bokeh. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a cinematic 1990s Wong Kar-wai "
            "Hong Kong movie still: medium close-up shot leaning by a rain-streaked neon diner "
            "glass window at night, wearing a retro dark trench coat and open-collar white shirt, "
            "looking toward the camera with moody emerald green and warm amber neon reflections "
            f"on his face, 35mm Kodak Vision3 film grain, anamorphic bokeh. {KONTEXT_IDENTITY_LOCK}"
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
        "subtitle": "重工金线龙袍 · 紫禁城晨光反差大片",
        "category": "荒诞反差",
        "badge": "高反差爽感",
        "accent": "from-amber-500/25 to-rose-500/20 border-amber-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "Place the exact person from the reference image into an epic historical cinema still: "
            "medium shot sitting with supreme authority on an ornate carved golden dragon throne "
            "inside the Forbidden City palace hall, wearing intricate crimson and gold embroidered "
            "imperial empress robes (bareheaded with her own natural hairstyle clearly visible), "
            f"warm golden morning sunbeams through the grand palace hall. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into an epic historical cinema still: "
            "medium shot sitting with supreme authority on an ornate carved golden dragon throne "
            "inside the Forbidden City palace hall, wearing intricate golden yellow embroidered "
            "imperial dragon robes (bareheaded with his own natural hairstyle clearly visible), "
            f"warm golden morning sunbeams through the grand palace hall. {KONTEXT_IDENTITY_LOCK}"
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
            "Place the exact person from the reference image into a cinematic IMAX space movie "
            "still: medium close-up standing on the grey lunar surface wearing a detailed white "
            "NASA EVA astronaut spacesuit with a crystal-clear completely transparent helmet visor "
            "so her entire face and hairstyle inside the helmet are 100% clearly visible, glowing "
            f"blue Earth rising in the pitch-black starry sky behind. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a cinematic IMAX space movie "
            "still: medium close-up standing on the grey lunar surface wearing a detailed white "
            "NASA EVA astronaut spacesuit with a crystal-clear completely transparent helmet visor "
            "so his entire face and hairstyle inside the helmet are 100% clearly visible, glowing "
            f"blue Earth rising in the pitch-black starry sky behind. {KONTEXT_IDENTITY_LOCK}"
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
            "Place the exact person from the reference image into a cinematic Blade Runner 2049 "
            "movie frame: medium close-up standing on a rain-slicked futuristic rooftop at night, "
            "wearing a sleek dark cyberpunk techwear high-collar jacket with glowing cyan LED trim "
            "on the collar, magenta and electric blue hologram city skyline bokeh behind, facing "
            f"camera. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a cinematic Blade Runner 2049 "
            "movie frame: medium close-up standing on a rain-slicked futuristic rooftop at night, "
            "wearing a sleek dark cyberpunk techwear high-collar jacket with glowing cyan LED trim "
            "on the collar, magenta and electric blue hologram city skyline bokeh behind, facing "
            f"camera. {KONTEXT_IDENTITY_LOCK}"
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
            "Place the exact person from the reference image into an Ang Lee wuxia cinema still: "
            "medium shot standing in a misty green bamboo forest in light rain, wearing flowing "
            "ivory and slate-blue traditional silk martial arts robes and holding an ancient "
            "sword hilt in hand, looking toward camera with resolute eyes, atmospheric mist, 35mm "
            f"film photography. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into an Ang Lee wuxia cinema still: "
            "medium shot standing in a misty green bamboo forest in light rain, wearing flowing "
            "charcoal and dark indigo traditional martial arts robes and holding an ancient sword "
            "hilt in hand, looking toward camera with resolute eyes, atmospheric mist, 35mm film "
            f"photography. {KONTEXT_IDENTITY_LOCK}"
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
        "subtitle": "麂皮猎装红领巾 · 落日边陲小镇赏金猎人",
        "category": "电影剧照",
        "badge": "西部史诗",
        "accent": "from-orange-500/25 to-amber-600/20 border-orange-500/40",
        "default_aspect": "cinema",
        "prompt_female": (
            "Place the exact person from the reference image into a cinematic 1899 Wild West "
            "movie frame: waist-up shot standing on a rustic wooden saloon porch at golden sunset, "
            "wearing a weathered brown suede frontier duster coat, leather vest, and red bandana "
            "tied loosely around her neck, warm golden rim light and frontier town bokeh behind. "
            f"{KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a cinematic 1899 Wild West "
            "movie frame: waist-up shot standing on a rustic wooden saloon porch at golden sunset, "
            "wearing a weathered brown suede frontier duster coat, leather vest, and red bandana "
            "tied loosely around his neck, warm golden rim light and frontier town bokeh behind. "
            f"{KONTEXT_IDENTITY_LOCK}"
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
        "subtitle": "18世纪丝绒金线礼服 · 伦勃朗暗调博物馆肖像",
        "category": "艺术典藏",
        "badge": "皇室公爵",
        "accent": "from-yellow-600/25 to-stone-500/20 border-yellow-500/40",
        "default_aspect": "portrait",
        "prompt_female": (
            "Place the exact person from the reference image into an 18th-century royal palace "
            "portrait in dramatic Rembrandt chiaroscuro lighting: waist-up shot wearing an opulent "
            "burgundy velvet royal gown embroidered with gold filigree and a pearl necklace "
            "(keeping her own natural hairstyle), dark classical museum canvas backdrop, rich "
            f"studio portrait lighting. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into an 18th-century royal palace "
            "portrait in dramatic Rembrandt chiaroscuro lighting: waist-up shot wearing an opulent "
            "navy blue velvet royal duke uniform jacket embroidered with gold filigree, gold "
            "epaulettes, and a white silk cravat (keeping his own natural hairstyle), dark "
            f"classical museum backdrop. {KONTEXT_IDENTITY_LOCK}"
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
            "Place the exact person from the reference image into a cinematic fantasy magic "
            "academy movie still: medium waist-up portrait wearing black and gold wizard robes "
            "over a white shirt and striped house tie, holding a glowing wooden magic wand in hand "
            "inside a grand Gothic hall filled with hundreds of floating candles in warm bokeh. "
            f"{KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a cinematic fantasy magic "
            "academy movie still: medium waist-up portrait wearing black and gold wizard robes "
            "over a white shirt and striped house tie, holding a glowing wooden magic wand in hand "
            "inside a grand Gothic hall filled with hundreds of floating candles in warm bokeh. "
            f"{KONTEXT_IDENTITY_LOCK}"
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
            "Place the exact person from the reference image into a Victorian London Sherlock "
            "Holmes mystery movie frame: medium close-up standing on a foggy cobblestone street at "
            "night under warm golden gaslight lamps, wearing a tailored tweed Ulster detective "
            "overcoat and dark scarf, holding an open brass pocket watch, blue night fog bokeh. "
            f"{KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a Victorian London Sherlock "
            "Holmes mystery movie frame: medium close-up standing on a foggy cobblestone street at "
            "night under warm golden gaslight lamps, wearing a tailored tweed Ulster detective "
            "overcoat and dark scarf, holding an open brass pocket watch, blue night fog bokeh. "
            f"{KONTEXT_IDENTITY_LOCK}"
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
        "badge": "夏日花火",
        "accent": "from-rose-500/25 to-indigo-500/20 border-rose-400/40",
        "default_aspect": "portrait",
        "prompt_female": (
            "Place the exact person from the reference image into a nostalgic summer festival "
            "cinema portrait: medium close-up at a seaside evening festival wearing an elegant "
            "navy floral cotton summer yukata, looking directly at camera as vibrant colorful "
            "fireworks bloom in the night sky bokeh behind, warm lantern glow on her face, 35mm "
            f"Fujifilm aesthetic. {KONTEXT_IDENTITY_LOCK}"
        ),
        "prompt_male": (
            "Place the exact person from the reference image into a nostalgic summer festival "
            "cinema portrait: medium close-up at a seaside evening festival wearing a classic dark "
            "indigo cotton summer yukata, looking directly at camera as vibrant colorful fireworks "
            "bloom in the night sky bokeh behind, warm lantern glow on his face, 35mm Fujifilm "
            f"aesthetic. {KONTEXT_IDENTITY_LOCK}"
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
    ("宇航员", "wearing a white NASA astronaut spacesuit with a clear transparent helmet visor"),
    ("太空", "inside a spacecraft cupola window overlooking glowing blue Earth"),
    ("月球", "standing on the grey lunar surface with Earth rising in the starry sky"),
    ("赛博", "on a neon rain-slicked cyberpunk street wearing a futuristic techwear jacket"),
    ("黑客", "surrounded by glowing holographic code screens in a high-tech control room"),
    ("皇帝", "sitting on a golden dragon throne wearing golden embroidered imperial dragon robes"),
    ("女皇", "sitting on a golden throne wearing crimson and gold embroidered imperial robes"),
    ("龙袍", "wearing intricate golden embroidered imperial dragon robes in a grand palace"),
    ("武侠", "in flowing martial arts robes standing in a misty green bamboo forest"),
    ("剑客", "wearing martial arts robes holding an ancient sword in mountain mist"),
    ("古风", "wearing elegant traditional silk hanfu in a lantern-lit classical courtyard"),
    ("汉服", "wearing intricate traditional silk hanfu among glowing night lanterns"),
    ("侦探", "wearing a tweed detective overcoat on a foggy gaslit Victorian street"),
    ("厨师", "wearing a crisp white Michelin head chef uniform cooking in a busy gourmet kitchen"),
    ("医生", "wearing a white medical coat with a stethoscope in a modern hospital"),
    ("飞行员", "wearing a leather aviation jacket standing on an airfield tarmac at sunset"),
    ("赛车", "wearing a Formula 1 red racing suit holding a racing helmet under arm in pit lane"),
    ("摇滚", "wearing a rock leather jacket playing electric guitar on a spotlight concert stage"),
    ("海盗", "wearing a leather pirate captain coat standing at a wooden ship wheel in ocean spray"),
    ("魔法", "wearing black and gold wizard robes holding a glowing wand in a candlelit hall"),
    ("油画", "in 18th-century velvet royal attire under dramatic Rembrandt portrait lighting"),
    ("牛仔", "wearing a brown suede western cowboy duster coat and red bandana at sunset"),
    ("海边", "standing by a turquoise ocean coast in golden hour breeze"),
    ("雪山", "wearing an alpine expedition parka on a snowy mountain peak at sunrise"),
    ("婚礼", "wearing formal tailored wedding attire in a sunlit floral courtyard"),
    ("红毯", "wearing glamorous haute couture attire on a film festival red carpet with camera flashes"),
    ("咖啡", "wearing cozy knitwear sitting by a sunlit wooden table in a vintage cafe"),
    ("便利店", "standing inside a neon-lit late-night convenience store holding warm oden"),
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
    del gender_style
    fragments: list[str] = []
    for zh, en in _CUSTOM_ZH_SCENE_TOKENS:
        if zh in idea:
            fragments.append(en)

    ascii_part = re.sub(r"[^\x20-\x7E]+", " ", idea).strip()
    if ascii_part:
        fragments.append(ascii_part)

    scene_desc = ", ".join(fragments) if fragments else "in a dramatic cinematic movie scene"
    prompt = (
        "Place the exact person from the reference image into a cinematic 35mm live-action movie "
        f"still: medium close-up shot {scene_desc}, looking toward camera, dramatic film lighting, "
        f"shallow depth of field, Kodak Vision3 film grain. {KONTEXT_IDENTITY_LOCK}"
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
    """Return (generation_prompt, theme_title, final_sub_zh, final_sub_en)."""
    clean_custom = custom_prompt.strip()
    if not clean_custom:
        theme = get_theme_or_default(theme_id)
        p_key = "prompt_female" if gender_style == "female" else "prompt_male"
        gen_prompt = str(theme[p_key])
        if not enable_subtitle:
            return gen_prompt, str(theme["title"]), "", ""
        if custom_subtitle_zh.strip():
            return (
                gen_prompt,
                str(theme["title"]),
                custom_subtitle_zh.strip(),
                custom_subtitle_en.strip(),
            )
        zh, en = pick_theme_subtitle(theme)
        return gen_prompt, str(theme["title"]), zh, en

    cfg = get_settings()
    if network_mode == "online" and cfg.deepseek_api_key:
        try:
            assert_url_allowed_for_mode("https://api.deepseek.com/chat/completions", network_mode)
            sys_msg = (
                "You write FLUX.1 Kontext image re-contextualization prompts. "
                "Given a user's scene idea, output strict JSON with keys: "
                '"prompt" (English, 45-70 words starting with '
                '"Place the exact person from the reference image into a cinematic 35mm movie still: " '
                "describing medium close-up costume, action, setting, and lighting, keeping their "
                "head/hair uncovered unless requested), "
                '"subtitle_zh" (witty 1-sentence Chinese movie line under 26 chars), '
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
                    full_prompt = f"{llm_prompt.rstrip('. ')}. {KONTEXT_IDENTITY_LOCK}"
                    zh = (
                        custom_subtitle_zh.strip()
                        or str(parsed.get("subtitle_zh") or clean_custom[:36]).strip()
                    )
                    en = (
                        custom_subtitle_en.strip()
                        or str(parsed.get("subtitle_en") or "").strip()
                    )
                    if not enable_subtitle:
                        zh, en = "", ""
                    return full_prompt, f"自由脑洞 · {clean_custom[:12]}", zh, en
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
