#!/usr/bin/env python3
import argparse
import re
from dataclasses import dataclass
from html import escape
from pathlib import Path
from urllib.parse import urlencode

try:
    from .sync import CATEGORIES, ROOT, read_local, write_if_changed
except ImportError:
    from sync import CATEGORIES, ROOT, read_local, write_if_changed

TOOL = "https://freebeat.ai/heygen-ai-video-generator"
REPO = "https://github.com/freebeatfit/awesome-heygen-video-prompts"
README_LIMIT = 512_000
PUBLIC_SOURCES = {
    "HeyGen AI Video Prompts": "https://www.heygen.com/ai-video-prompts",
    "Masonry": "https://masonry.so/models/heygen-video",
    "fal.ai": "https://fal.ai/models/heygen/heygen-video/text-to-video",
    "WaveSpeed": "https://wavespeed.ai/models/heygen/video-1.0/text-to-video",
    "HeyGen Blog": "https://www.heygen.com/blog/how-to-write-ai-video-prompts",
}

MODE_LABELS = {
    "en": {"t2v": "Text-to-Video", "i2v": "Image-to-Video", "reference": "Reference-to-Video"},
    "zh-CN": {"t2v": "文生视频", "i2v": "图生视频", "reference": "参考图生视频"},
    "ja": {"t2v": "テキストから動画", "i2v": "画像から動画", "reference": "参照から動画"},
    "ko": {"t2v": "텍스트 투 비디오", "i2v": "이미지 투 비디오", "reference": "레퍼런스 투 비디오"},
    "es": {"t2v": "Texto a vídeo", "i2v": "Imagen a vídeo", "reference": "Referencia a vídeo"},
    "pt": {"t2v": "Texto para vídeo", "i2v": "Imagem para vídeo", "reference": "Referência para vídeo"},
    "fr": {"t2v": "Texte vers vidéo", "i2v": "Image vers vidéo", "reference": "Référence vers vidéo"},
    "de": {"t2v": "Text-zu-Video", "i2v": "Bild-zu-Video", "reference": "Referenz-zu-Video"},
}


@dataclass(frozen=True)
class Labels:
    language: str
    counts: str
    make: str
    intro: str
    comparison: str
    columns: tuple
    rows: tuple
    contents: str
    categories: tuple
    prompt: str
    full_prompt: str
    try_it: str
    skill: str
    skill_text: str
    add: str
    issue: str
    pull_request: str
    sister_repo: str
    star: str
    credits: str
    credit_text: str


LABELS = {
    "en": Labels(
        "English",
        "{prompts} prompts from {creators} sources, updated daily",
        "Try HeyGen Video now",
        "**HeyGen Video** is HeyGen's first general-purpose AI video model, built on MiniMax H3 and post-trained by HeyGen (released September 30, 2026). "
        "It supports **text-to-video, image-to-video, and reference-to-video** with **native synced sound, including natural dialogue**.",
        "This README vs. Freebeat one-click tool",
        ("This README", "Freebeat one-click tool"),
        (
            ("Prompt", "Copy the text and paste it elsewhere", "Already loaded on Freebeat, ready to run"),
            ("Tool & mode", "Hunt for a host supporting text, image, or reference", "Text, image, and reference modes in one place"),
            ("Ratio & length", "Set aspect ratio and clip length by hand", "Pick ratio and length with one click"),
            ("Sound & dialogue", "Wrestle with audio tracks after export", "Generate directly with native synced sound"),
            ("Music video", "Stitch scenes together manually", "Turn any song into a full music video"),
        ),
        "Contents",
        (
            "Music & Dance",
            "Product & Brand Ads",
            "Dialogue & Creator",
            "Characters & Stories",
            "Sports & Action",
            "Animals & Creatures",
            "Places & Scenes",
            "More",
        ),
        "Prompt",
        "Read the full prompt",
        "Try it on Freebeat",
        "Install as a skill",
        "Use these HeyGen Video prompts directly in Claude Code or Codex.",
        "Contribute a prompt",
        "Submit an issue",
        "Open a pull request",
        "Also check out our sister collection:",
        "Star this repo to bookmark it and catch daily prompt updates.",
        "Credits",
        "Every prompt and preview belongs to the creator or publisher credited on its entry. Sources indexed here:",
    ),
    "zh-CN": Labels(
        "简体中文",
        "收录来自 {creators} 个来源的 {prompts} 条精选提示词，每日自动更新",
        "立即体验 HeyGen Video",
        "**HeyGen Video** 是 HeyGen 推出的首款通用 AI 视频模型，基于 MiniMax H3 底座并由 HeyGen 深度后训练（2026 年 9 月 30 日前后发布）。"
        "它同时支持**文生视频、图生视频与参考图生视频**，并可直接生成**音画同步的原生音效与自然人声对白**。",
        "直接复制提示词 vs. Freebeat 一键生成",
        ("在本 README 手动操作", "用 Freebeat 一键直达"),
        (
            ("提示词", "复制文字、自己找地方粘贴修改", "点击即自动带入提示词，打开就能用"),
            ("模型与模式", "到处找支持文生、图生或参考图的入口", "文生、图生、参考图模式一站切齐"),
            ("画幅与时长", "每次都要手动配置比例和秒数", "点选画幅比例和时长，一键发起生成"),
            ("配音与音效", "导出后还得单独找配音或配音效", "直接输出带原生同步音效与对白的视频"),
            ("音乐视频", "自己一镜一镜剪辑拼片", "上传任意歌曲即可直接做成完整 MV"),
        ),
        "目录",
        (
            "音乐与舞蹈",
            "产品与品牌广告",
            "对白与口播创作",
            "角色与剧情短片",
            "运动与动作",
            "动物与生灵",
            "场景与空镜",
            "更多",
        ),
        "查看提示词",
        "阅读完整提示词",
        "在 Freebeat 试做",
        "安装为 Agent 技能",
        "把这套提示词库直接装进 Claude Code 或 Codex，按场景自动挑选并改写。",
        "贡献提示词",
        "提交 Issue",
        "发起 Pull Request",
        "也欢迎收藏我们的姐妹仓库：",
        "点个 Star 收藏本仓库，随时回来翻看每日新增的优质提示词。",
        "鸣谢",
        "每条提示词与预览图均归对应条目署名的创作者或官方发布方所有。本仓库收录的公开来源包括：",
    ),
    "ja": Labels(
        "日本語",
        "{creators} つのソースから厳選した {prompts} 件のプロンプトを毎日更新",
        "今すぐ HeyGen Video を試す",
        "**HeyGen Video** は、MiniMax H3 をベースに HeyGen が独自にポストトレーニングを施した初の汎用 AI 動画モデルです（2026 年 9 月 30 日頃公開）。"
        "**テキスト・画像・参照素材からの動画生成**に対応し、**セリフを含む自然なネイティブ音声を映像と同時生成**できます。",
        "この README でコピー vs. Freebeat でワンクリック",
        ("この README から手動実行", "Freebeat ワンクリックツール"),
        (
            ("プロンプト", "コピーして別サイトへ貼り付け", "入力済みの状態で開くため、すぐ生成可能"),
            ("ツール・モード", "テキスト・画像・参照に対応する環境を探す", "全モードをひとつの画面で切り替え"),
            ("比率・尺", "画面比率や秒数を毎回設定する", "比率と尺を選んでワンクリック生成"),
            ("音声・セリフ", "書き出し後に音や声を別途合わせる", "映像と同期したネイティブ音声付きで出力"),
            ("ミュージックビデオ", "カットを手作業でつなぎ合わせる", "好きな曲からそのまま MV を制作"),
        ),
        "目次",
        (
            "音楽・ダンス",
            "プロダクト・ブランド広告",
            "会話・クリエイター",
            "キャラクター・ストーリー",
            "スポーツ・アクション",
            "動物・クリーチャー",
            "風景・シーン",
            "その他",
        ),
        "プロンプト",
        "プロンプト全文を読む",
        "Freebeat で試す",
        "スキルとしてインストール",
        "Claude Code や Codex に導入して、目的に合う HeyGen Video プロンプトをすぐ呼び出せます。",
        "プロンプトを投稿",
        "Issue を作成",
        "プルリクエストを送る",
        "姉妹リポジトリもあわせてご覧ください：",
        "スターを付けてブックマークしておくと、毎日の更新をすぐ確認できます。",
        "クレジット",
        "各プロンプトとプレビュー画像の権利は、それぞれの項目に記載されたクリエイターおよび公開元に帰属します。収録元：",
    ),
    "ko": Labels(
        "한국어",
        "{creators}개 출처에서 엄선한 프롬프트 {prompts}개, 매일 업데이트",
        "지금 HeyGen Video 사용해 보기",
        "**HeyGen Video**는 MiniMax H3를 기반으로 HeyGen이 후속 학습해 선보인 첫 범용 AI 비디오 모델입니다(2026년 9월 30일경 출시). "
        "**텍스트·이미지·레퍼런스 투 비디오**를 모두 지원하며, **자연스러운 대사를 포함한 네이티브 싱크 사운드**를 함께 만들어 냅니다.",
        "이 README에서 복사 vs. Freebeat 원클릭 도구",
        ("이 README에서 직접 사용", "Freebeat 원클릭 도구"),
        (
            ("프롬프트", "텍스트를 복사해 다른 도구에 붙여넣기", "프롬프트가 바로 채워진 상태로 열림"),
            ("도구와 모드", "텍스트·이미지·레퍼런스 지원 사이트 찾기", "한 화면에서 모든 생성 모드 지원"),
            ("비율과 길이", "화면 비율과 영상 길이를 직접 설정", "원하는 비율과 길이를 고르고 바로 생성"),
            ("사운드와 대사", "렌더링 후 오디오를 따로 맞추기", "영상과 딱 맞는 네이티브 사운드로 바로 생성"),
            ("뮤직비디오", "클립을 하나씩 이어 붙여 편집하기", "원하는 곡으로 완성형 뮤직비디오 제작"),
        ),
        "목차",
        (
            "음악과 댄스",
            "제품과 브랜드 광고",
            "대화와 크리에이터",
            "캐릭터와 스토리",
            "스포츠와 액션",
            "동물과 크리처",
            "장소와 씬",
            "기타",
        ),
        "프롬프트",
        "전체 프롬프트 보기",
        "Freebeat에서 사용해 보기",
        "스킬로 설치하기",
        "Claude Code나 Codex에서 이 프롬프트 모음을 바로 검색하고 변형해 보세요.",
        "프롬프트 제보하기",
        "이슈 등록",
        "풀 리퀘스트 열기",
        "자매 저장소도 함께 둘러보세요:",
        "이 저장소에 스타를 눌러 즐겨찾기하고 매일 올라오는 새 프롬프트를 확인하세요.",
        "출처",
        "모든 프롬프트와 미리보기는 각 항목에 표기된 크리에이터 및 원출처에 귀속됩니다. 수록 출처:",
    ),
    "es": Labels(
        "Español",
        "{prompts} prompts de {creators} fuentes, actualizados a diario",
        "Probar HeyGen Video ahora",
        "**HeyGen Video** es el primer modelo generalista de vídeo con IA de HeyGen, construido sobre MiniMax H3 y ajustado mediante post-entrenamiento por el equipo de HeyGen (lanzado alrededor del 30 de septiembre de 2026). "
        "Admite **texto a vídeo, imagen a vídeo y referencia a vídeo** con **sonido nativo sincronizado, incluido diálogo natural**.",
        "Este README frente a Freebeat en un clic",
        ("Este README", "Herramienta Freebeat en un clic"),
        (
            ("Prompt", "Copiar el texto y buscar dónde pegarlo", "Se abre ya cargado en Freebeat, listo para lanzar"),
            ("Modo y herramienta", "Buscar una web compatible con texto, imagen o referencia", "Texto, imagen y referencia reunidos en un solo lugar"),
            ("Formato y duración", "Configurar relación de aspecto y segundos manualmente", "Elige proporción y duración con un clic"),
            ("Sonido y diálogo", "Añadir audio o voces después de exportar", "Genera directamente con sonido nativo sincronizado"),
            ("Videoclip", "Montar cada plano a mano", "Convierte cualquier canción en un videoclip completo"),
        ),
        "Índice",
        (
            "Música y baile",
            "Producto y publicidad",
            "Diálogo y creadores",
            "Personajes e historias",
            "Deporte y acción",
            "Animales y criaturas",
            "Lugares y escenas",
            "Más",
        ),
        "Prompt",
        "Leer el prompt completo",
        "Pruébalo en Freebeat",
        "Instalar como skill",
        "Usa estos prompts de HeyGen Video directamente desde Claude Code o Codex.",
        "Aportar un prompt",
        "Abrir una issue",
        "Enviar una pull request",
        "Descubre también nuestro repositorio hermano:",
        "Dale una estrella a este repositorio para guardarlo y recibir nuevas ideas cada día.",
        "Créditos",
        "Cada prompt y vista previa pertenece al creador o plataforma citada en su ficha. Fuentes incluidas:",
    ),
    "pt": Labels(
        "Português",
        "{prompts} prompts de {creators} fontes, com atualização diária",
        "Testar o HeyGen Video agora",
        "**HeyGen Video** é o primeiro modelo de vídeo com IA de uso geral da HeyGen, desenvolvido sobre a base MiniMax H3 com pós-treinamento próprio da HeyGen (lançado por volta de 30 de setembro de 2026). "
        "Ele gera vídeos a partir de **texto, imagem ou referências**, já com **áudio nativo sincronizado — inclusive diálogos**.",
        "Este README vs. Freebeat em um clique",
        ("Este README", "Freebeat em um clique"),
        (
            ("Prompt", "Copiar o texto e procurar onde colar", "Abre já preenchido no Freebeat, pronto para gerar"),
            ("Ferramenta e modo", "Procurar suporte para texto, imagem ou referência", "Texto, imagem e referência no mesmo lugar"),
            ("Proporção e duração", "Ajustar formato e tempo manualmente", "Escolha a proporção e a duração em um clique"),
            ("Som e diálogo", "Lidar com trilhas e vozes depois do render", "Gere direto com áudio nativo sincronizado"),
            ("Videoclipe", "Editar corte por corte por conta própria", "Transforme qualquer música em um videoclipe"),
        ),
        "Índice",
        (
            "Música e dança",
            "Produtos e anúncios",
            "Diálogo e criadores",
            "Personagens e histórias",
            "Esportes e ação",
            "Animais e criaturas",
            "Cenários e lugares",
            "Mais",
        ),
        "Prompt",
        "Ler o prompt completo",
        "Experimente no Freebeat",
        "Instalar como skill",
        "Use estes prompts do HeyGen Video direto no Claude Code ou no Codex.",
        "Contribuir com um prompt",
        "Abrir uma issue",
        "Enviar um pull request",
        "Conheça também o nosso repositório irmão:",
        "Dê uma estrela neste repositório para salvá-lo nos favoritos e acompanhar as atualizações diárias.",
        "Créditos",
        "Todos os prompts e prévias pertencem aos criadores e plataformas creditados em cada item. Fontes indexadas:",
    ),
    "fr": Labels(
        "Français",
        "{prompts} prompts issus de {creators} sources, mis à jour chaque jour",
        "Essayer HeyGen Video maintenant",
        "**HeyGen Video** est le premier modèle vidéo IA généraliste de HeyGen, bâti sur MiniMax H3 et affiné par post-entraînement chez HeyGen (sorti autour du 30 septembre 2026). "
        "Il prend en charge la génération **texte vers vidéo, image vers vidéo et référence vers vidéo**, avec **son natif synchronisé et dialogues naturels**.",
        "Ce README face à Freebeat en un clic",
        ("Ce README", "Outil Freebeat en un clic"),
        (
            ("Prompt", "Copier le texte et chercher où le coller", "Déjà prérempli dans Freebeat, prêt à lancer"),
            ("Outil et mode", "Trouver un service gérant texte, image et référence", "Texte, image et référence réunis au même endroit"),
            ("Format et durée", "Régler le ratio et la longueur à la main", "Choisissez le format et la durée en un clic"),
            ("Son et dialogue", "Gérer l'audio séparément après export", "Générez directement avec le son natif synchronisé"),
            ("Clip musical", "Monter chaque plan vous-même", "Transformez n'importe quel morceau en clip"),
        ),
        "Sommaire",
        (
            "Musique et danse",
            "Produits et publicités",
            "Dialogue et créateurs",
            "Personnages et récits",
            "Sport et action",
            "Animaux et créatures",
            "Lieux et décors",
            "Autres",
        ),
        "Prompt",
        "Lire le prompt complet",
        "Essayer sur Freebeat",
        "Installer comme skill",
        "Exploitez ces prompts HeyGen Video directement depuis Claude Code ou Codex.",
        "Proposer un prompt",
        "Ouvrir une issue",
        "Proposer une pull request",
        "Découvrez aussi notre dépôt frère :",
        "Ajoutez une étoile à ce dépôt pour le retrouver facilement et suivre les ajouts quotidiens.",
        "Crédits",
        "Chaque prompt et aperçu appartient au créateur ou à l'éditeur cité sur sa fiche. Sources référencées :",
    ),
    "de": Labels(
        "Deutsch",
        "{prompts} Prompts aus {creators} Quellen, täglich aktualisiert",
        "HeyGen Video jetzt ausprobieren",
        "**HeyGen Video** ist HeyGens erstes universelles KI-Videomodell — entwickelt auf Basis von MiniMax H3 mit eigenem Post-Training von HeyGen (veröffentlicht um den 30. September 2026). "
        "Es beherrscht **Text-zu-Video, Bild-zu-Video und Referenz-zu-Video** inklusive **nativ synchronisiertem Ton und natürlicher Sprache**.",
        "Dieses README vs. Freebeat mit einem Klick",
        ("Dieses README", "Freebeat-Ein-Klick-Tool"),
        (
            ("Prompt", "Text kopieren und passendes Tool suchen", "Direkt in Freebeat geladen, sofort startklar"),
            ("Modus & Tool", "Plattform für Text, Bild oder Referenz heraussuchen", "Text, Bild und Referenz an einem Ort"),
            ("Format & Länge", "Seitenverhältnis und Dauer manuell einstellen", "Format und Länge mit einem Klick wählen"),
            ("Ton & Dialog", "Audio nachträglich anlegen oder abmischen", "Direkt mit nativ synchronisiertem Ton erzeugen"),
            ("Musikvideo", "Szenen selbst zusammenschneiden", "Aus jedem Song ein fertiges Musikvideo machen"),
        ),
        "Inhalt",
        (
            "Musik & Tanz",
            "Produkt- & Markenclips",
            "Dialog & Creator",
            "Figuren & Geschichten",
            "Sport & Action",
            "Tiere & Wesen",
            "Orte & Szenen",
            "Mehr",
        ),
        "Prompt",
        "Vollständigen Prompt lesen",
        "Auf Freebeat ausprobieren",
        "Als Skill installieren",
        "Nutze diese HeyGen-Video-Prompts direkt in Claude Code oder Codex.",
        "Prompt beitragen",
        "Issue einreichen",
        "Pull Request öffnen",
        "Schau dir auch unsere Schwester-Sammlung an:",
        "Gib diesem Repository einen Stern als Lesezeichen für tägliche Prompt-Updates.",
        "Quellen & Rechte",
        "Alle Prompts und Vorschaubilder gehören den jeweils genannten Kreativen und Herausgebern. Erfasste Quellen:",
    ),
}


def freebeat_url(prompt_id=None):
    query = {"prompt_id": prompt_id} if prompt_id else {}
    query.update(utm_source="github", utm_medium="awesome_repo", utm_campaign="heygen-video")
    return f"{TOOL}?{urlencode(query)}"


def readme_path(language):
    return Path("README.md" if language == "en" else f"README.{language}.md")


def code_block(prompt):
    longest = max((len(run) for run in re.findall(r"`+", prompt)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{prompt}\n{fence}"


def image_link(entry, width, prefix=""):
    url = escape(freebeat_url(entry["id"]), quote=True)
    title = escape(entry["title"], quote=True)
    path = f"{prefix}previews/{entry['id']}.jpg"
    return f'<a href="{url}"><img src="{path}" width="{width}" alt="{title}" title="{title}"></a>'


def hero(grouped):
    with_preview = [[e for e in group if e.get("preview")] for group in grouped.values()]
    first_group, *other_groups = with_preview
    picks = first_group[:3]
    picks.extend(group[0] for group in other_groups if group)
    picked = {entry["id"] for entry in picks}
    extras = [
        entry
        for group in with_preview
        for entry in group
        if entry["id"] not in picked
    ]
    return (picks + extras)[:9]


def metadata_badges(entry, language):
    mode_map = MODE_LABELS.get(language, MODE_LABELS["en"])
    parts = [mode_map.get(entry.get("mode", "t2v"), entry.get("mode", "t2v"))]
    if entry.get("aspect_ratio"):
        parts.append(entry["aspect_ratio"])
    if entry.get("duration"):
        parts.append(str(entry["duration"]))
    return " · ".join(f"`{part}`" for part in parts)


def render_entry(entry, language, labels, compact, prefix=""):
    entry_id = entry["id"]
    text = entry["prompt"]
    lines = [
        f'<a id="{entry_id}"></a>',
        f"### {escape(entry['title'])}",
        "",
    ]
    if entry.get("preview"):
        lines += [image_link(entry, 260, prefix), ""]
    meta = metadata_badges(entry, language)
    lines += [
        f"[{escape(entry['creator'])}]({entry['source_url']}) · {meta} · **[{labels.try_it} →]({freebeat_url(entry_id)})**",
        "",
        "<details>",
        f"<summary>{labels.prompt}</summary>",
        "",
        code_block("\n".join(text.splitlines()[:3])[:250] + "…" if compact else text),
        "",
    ]
    if compact:
        lines += [f"[{labels.full_prompt}](prompts/{entry['category']}.md#{entry_id})", ""]
    lines += ["</details>", ""]
    return "\n".join(lines)


def render_readme(language, grouped, compact):
    labels = LABELS[language]
    entries = [entry for group in grouped.values() for entry in group]
    names = dict(zip(CATEGORIES, labels.categories, strict=True))
    language_row = " | ".join(
        f"**{other.language}**" if code == language else f"[{other.language}]({readme_path(code)})"
        for code, other in LABELS.items()
    )
    counts = labels.counts.format(
        prompts=len(entries),
        creators=len({e["creator"].lower() for e in entries}),
    )
    lines = [language_row, "", "# Awesome HeyGen Video Prompts", ""]
    images = hero(grouped)
    for start in range(0, len(images), 3):
        cells = " ".join(image_link(entry, 240) for entry in images[start : start + 3])
        lines.append(f'<p align="center">{cells}</p>')
    lines += [
        "",
        f"**{counts}**",
        "",
        f"**[▶ {labels.make} →]({freebeat_url()})**",
        "",
        labels.intro,
        "",
        f"## {labels.comparison}",
        "",
        f"|  | {labels.columns[0]} | {labels.columns[1]} |",
        "| --- | --- | --- |",
    ]
    lines.extend(f"| **{aspect}** | {copy} | {click} |" for aspect, copy, click in labels.rows)
    lines += ["", f"## {labels.contents}", ""]
    lines.extend(
        f"- [{names[key]}](#{key}) ({len(group)})" for key, group in grouped.items() if group
    )
    lines += [
        f"- [{labels.skill}](#install-as-a-skill)",
        f"- [{labels.add}](#add-a-prompt)",
        "",
    ]
    for key, group in grouped.items():
        if group:
            lines += [f'<a id="{key}"></a>', f"## {names[key]}", ""]
            lines.extend(render_entry(entry, language, labels, compact) for entry in group)
    sources = " · ".join(f"[{name}]({url})" for name, url in PUBLIC_SOURCES.items())
    lines += [
        '<a id="install-as-a-skill"></a>',
        f"## {labels.skill}",
        "",
        f"{labels.skill_text} [SKILL.md](SKILL.md)",
        "",
        '<a id="add-a-prompt"></a>',
        f"## {labels.add}",
        "",
        f"[{labels.issue}]({REPO}/issues/new?template=add-a-prompt.yml) · "
        f"[{labels.pull_request}]({REPO}/compare)",
        "",
        f"{labels.sister_repo} [Awesome MAGI-2 Prompts](https://github.com/freebeatfit/awesome-magi-2-prompts)",
        "",
        f"★ **{labels.star}**",
        "",
        f"## {labels.credits}",
        "",
        f"{labels.credit_text} {sources}",
        "",
        "[MIT](LICENSE)",
        "",
    ]
    return "\n".join(lines)


def render_all(entries):
    grouped = {category: [] for category in CATEGORIES}
    ordered = sorted(
        enumerate(entries),
        key=lambda pair: (not pair[1].get("preview", False), pair[0]),
    )
    for _, entry in ordered:
        category = entry["category"] if entry["category"] in grouped else "more"
        grouped[category].append(entry)
    pages = {readme_path(lang): render_readme(lang, grouped, compact=False) for lang in LABELS}
    if all(len(page.encode("utf-8")) < README_LIMIT for page in pages.values()):
        return pages
    pages = {readme_path(lang): render_readme(lang, grouped, compact=True) for lang in LABELS}
    if any(len(page.encode("utf-8")) >= README_LIMIT for page in pages.values()):
        raise ValueError("README exceeds the 512 KB limit even with prompt excerpts")
    for category, title in zip(CATEGORIES, LABELS["en"].categories, strict=True):
        if grouped[category]:
            rendered = "\n".join(
                render_entry(entry, "en", LABELS["en"], False, "../")
                for entry in grouped[category]
            )
            pages[Path("prompts") / f"{category}.md"] = (
                f"# {title}\n\n[Back to the gallery](../README.md#{category})\n\n{rendered}"
            )
    return pages


def main():
    parser = argparse.ArgumentParser(description="Generate the localized HeyGen Video galleries.")
    parser.add_argument("--check", action="store_true", help="Fail if generated Markdown is stale.")
    args = parser.parse_args()
    entries = read_local(ROOT / "data/prompts.json", None)
    if entries is None:
        parser.error("data/prompts.json is missing; run scripts/sync.py first")
    stale = []
    for name, page in render_all(entries).items():
        path = ROOT / name
        expected = page.encode("utf-8")
        if args.check:
            if not path.exists() or path.read_bytes() != expected:
                stale.append(str(name))
        else:
            write_if_changed(path, expected)
    if stale:
        print("Stale files: " + ", ".join(stale))
        return 1
    print("README and category pages are current." if args.check else "Generated README and category pages.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
