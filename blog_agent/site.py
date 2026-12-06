from __future__ import annotations

import html
import hashlib
import json
import os
import re
import shutil
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from string import Template
from urllib.parse import quote, urlsplit, urlunsplit

import markdown
import yaml

from .images import ImageAgent
from .movie_pipeline import MovieRecord, load_movies
from .netflix_pipeline import NetflixRecord
from .prompts import classify_press_template
from .product_links import PRODUCT_LINKS, ProductLink
from .quality_filters import InvalidContentData, is_legacy_junk_post
from .trends import CATEGORY_SEEDS


@dataclass
class Post:
    title: str
    date: datetime
    category: str
    tags: list[str]
    slug: str
    excerpt: str
    body_html: str
    cover_image: str = ""
    cover_image_alt: str = ""
    author: str = ""
    source_links: list[tuple[str, str]] | None = None
    word_count: int = 0
    quality_score: float = 0.0


AUTHOR_NAMES = [
    "알렉스",
    "민준",
    "서윤",
    "지호",
    "하린",
    "도윤",
    "유진",
    "리아",
    "현우",
    "나윤",
]

GTM_CONTAINER_ID = "GTM-PRH78BZK"
GTM_HEAD_HTML = f"""<!-- Google Tag Manager -->
<script defer>(function(w,d,s,l,i){{w[l]=w[l]||[];w[l].push({{'gtm.start':
new Date().getTime(),event:'gtm.js'}});var f=d.getElementsByTagName(s)[0],
j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.defer=true;
j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);
}})(window,document,'script','dataLayer','{GTM_CONTAINER_ID}');</script>
<!-- End Google Tag Manager -->"""
GTM_BODY_HTML = f"""<!-- Google Tag Manager (noscript) -->
<noscript><iframe src="https://www.googletagmanager.com/ns.html?id={GTM_CONTAINER_ID}"
height="0" width="0" style="display:none;visibility:hidden"></iframe></noscript>
<!-- End Google Tag Manager (noscript) -->"""
GLOBAL_NAV_CATEGORIES: tuple[str, ...] = (*CATEGORY_SEEDS.keys(), "영화")

LANGUAGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ko", "한국어"),
    ("en", "English"),
    ("ja", "日本語"),
    ("zh-CN", "中文"),
    ("es", "Español"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("pt", "Português"),
    ("vi", "Tiếng Việt"),
    ("id", "Indonesia"),
    ("th", "ไทย"),
    ("ar", "العربية"),
)

LANGUAGE_BASE_ALIASES: dict[str, str] = {
    "zh": "zh-CN",
}

GOVERNMENT_GLOBAL_PAGES: dict[str, dict[str, str]] = {
    "ko": {
        "filename": "government-press.html",
        "title": "한국 정부·공공기관 보도기사",
        "kicker": "공식 발표 글로벌 검색 허브",
        "description": "한국 정부부처와 공공기관의 보도기사를 한곳에서 확인할 수 있는 페이지입니다.",
        "intro": "재정, 기술, 문화, 보건, 안전, 고용, 교통 등 주요 정부·공공기관 발표를 분야별 기사로 정리합니다.",
        "terms": "한국 정부 보도자료, 공공기관 소식, 중앙부처 발표, 정책 브리핑",
        "lang_name": "한국어",
    },
    "en": {
        "filename": "government-press-en.html",
        "title": "Korean Government and Public Agency Press Articles",
        "kicker": "Global search hub for official Korean announcements",
        "description": "Browse Korean ministry and public agency press articles on policy, technology, culture, health, safety, labor, transport, and public services.",
        "intro": "BriefWave curates official announcements from Korean ministries and public institutions into readable news briefings with source-oriented context.",
        "terms": "Korean government press release, South Korea ministry news, public agency announcement, policy briefing Korea",
        "lang_name": "English",
    },
    "ja": {
        "filename": "government-press-ja.html",
        "title": "韓国政府・公共機関のプレス記事",
        "kicker": "韓国公式発表の検索ハブ",
        "description": "韓国の省庁・公共機関による政策、技術、文化、保健、安全、雇用、交通分野の発表記事をまとめています。",
        "intro": "BriefWaveは韓国政府と公共機関の公式発表を、読みやすいニュース形式で整理します。",
        "terms": "韓国政府プレスリリース, 韓国省庁ニュース, 公共機関発表, 韓国政策ブリーフィング",
        "lang_name": "日本語",
    },
    "zh-CN": {
        "filename": "government-press-zh-cn.html",
        "title": "韩国政府和公共机构新闻稿文章",
        "kicker": "韩国官方公告全球搜索入口",
        "description": "查看韩国政府部门和公共机构有关政策、科技、文化、卫生、安全、就业、交通和公共服务的新闻文章。",
        "intro": "BriefWave 将韩国政府和公共机构的官方公告整理成便于阅读的新闻简报。",
        "terms": "韩国政府新闻稿, 韩国部委新闻, 公共机构公告, 韩国政策简报",
        "lang_name": "中文",
    },
    "es": {
        "filename": "government-press-es.html",
        "title": "Artículos de prensa del gobierno y agencias públicas de Corea",
        "kicker": "Centro global de búsqueda para anuncios oficiales de Corea",
        "description": "Consulta artículos sobre comunicados de ministerios y agencias públicas de Corea en política, tecnología, cultura, salud, seguridad, empleo y transporte.",
        "intro": "BriefWave organiza anuncios oficiales de ministerios e instituciones públicas de Corea en resúmenes informativos legibles.",
        "terms": "comunicado del gobierno coreano, noticias de ministerios de Corea, agencia pública Corea, política pública Corea",
        "lang_name": "Español",
    },
    "fr": {
        "filename": "government-press-fr.html",
        "title": "Articles de presse du gouvernement et des organismes publics coréens",
        "kicker": "Hub de recherche mondial pour les annonces officielles coréennes",
        "description": "Retrouvez les annonces des ministères et organismes publics coréens sur les politiques, la technologie, la culture, la santé, la sécurité, l'emploi et les transports.",
        "intro": "BriefWave transforme les annonces officielles coréennes en synthèses d'actualité lisibles et contextualisées.",
        "terms": "communiqué du gouvernement coréen, actualités ministères Corée, organisme public Corée, politique publique Corée",
        "lang_name": "Français",
    },
    "de": {
        "filename": "government-press-de.html",
        "title": "Presseartikel koreanischer Ministerien und öffentlicher Einrichtungen",
        "kicker": "Globaler Suchhub für offizielle Ankündigungen aus Korea",
        "description": "Lesen Sie Artikel zu Mitteilungen koreanischer Ministerien und öffentlicher Einrichtungen über Politik, Technologie, Kultur, Gesundheit, Sicherheit, Arbeit und Verkehr.",
        "intro": "BriefWave bereitet offizielle Meldungen aus Korea als verständliche Nachrichtenbriefings auf.",
        "terms": "Pressemitteilung koreanische Regierung, Ministerium Korea Nachrichten, öffentliche Einrichtung Korea, Politikbriefing Korea",
        "lang_name": "Deutsch",
    },
    "pt": {
        "filename": "government-press-pt.html",
        "title": "Artigos de imprensa do governo e órgãos públicos da Coreia",
        "kicker": "Hub global de busca para anúncios oficiais da Coreia",
        "description": "Veja artigos sobre comunicados de ministérios e órgãos públicos coreanos em política, tecnologia, cultura, saúde, segurança, trabalho e transporte.",
        "intro": "O BriefWave organiza anúncios oficiais da Coreia em briefings de notícias claros e contextualizados.",
        "terms": "comunicado do governo coreano, notícias ministérios Coreia, agência pública Coreia, política pública Coreia",
        "lang_name": "Português",
    },
    "vi": {
        "filename": "government-press-vi.html",
        "title": "Bài viết thông cáo của chính phủ và cơ quan công Hàn Quốc",
        "kicker": "Trung tâm tìm kiếm toàn cầu cho thông báo chính thức của Hàn Quốc",
        "description": "Theo dõi bài viết về thông cáo của bộ ngành và cơ quan công Hàn Quốc trong chính sách, công nghệ, văn hóa, y tế, an toàn, lao động và giao thông.",
        "intro": "BriefWave biên tập thông báo chính thức của Hàn Quốc thành các bản tin dễ đọc, có bối cảnh.",
        "terms": "thông cáo chính phủ Hàn Quốc, tin bộ ngành Hàn Quốc, cơ quan công Hàn Quốc, chính sách Hàn Quốc",
        "lang_name": "Tiếng Việt",
    },
    "id": {
        "filename": "government-press-id.html",
        "title": "Artikel siaran pers pemerintah dan lembaga publik Korea",
        "kicker": "Pusat pencarian global untuk pengumuman resmi Korea",
        "description": "Temukan artikel pengumuman kementerian dan lembaga publik Korea tentang kebijakan, teknologi, budaya, kesehatan, keselamatan, tenaga kerja, dan transportasi.",
        "intro": "BriefWave menyusun pengumuman resmi Korea menjadi ringkasan berita yang mudah dibaca.",
        "terms": "siaran pers pemerintah Korea, berita kementerian Korea, lembaga publik Korea, kebijakan Korea",
        "lang_name": "Indonesia",
    },
    "th": {
        "filename": "government-press-th.html",
        "title": "บทความข่าวประชาสัมพันธ์รัฐบาลและหน่วยงานสาธารณะเกาหลี",
        "kicker": "ศูนย์ค้นหาระดับโลกสำหรับประกาศทางการของเกาหลี",
        "description": "อ่านบทความจากกระทรวงและหน่วยงานสาธารณะของเกาหลีเกี่ยวกับนโยบาย เทคโนโลยี วัฒนธรรม สุขภาพ ความปลอดภัย แรงงาน และการคมนาคม",
        "intro": "BriefWave จัดเรียงประกาศทางการของเกาหลีเป็นบทสรุปข่าวที่อ่านง่ายและมีบริบท",
        "terms": "ข่าวประชาสัมพันธ์รัฐบาลเกาหลี, ข่าวกระทรวงเกาหลี, หน่วยงานสาธารณะเกาหลี, นโยบายเกาหลี",
        "lang_name": "ไทย",
    },
    "ar": {
        "filename": "government-press-ar.html",
        "title": "مقالات بيانات الحكومة والهيئات العامة الكورية",
        "kicker": "مركز بحث عالمي للإعلانات الرسمية الكورية",
        "description": "تابع مقالات عن بيانات الوزارات والهيئات العامة في كوريا حول السياسات والتقنية والثقافة والصحة والسلامة والعمل والنقل.",
        "intro": "يقوم BriefWave بتنظيم الإعلانات الرسمية الكورية في موجزات إخبارية واضحة وسهلة القراءة.",
        "terms": "بيان صحفي للحكومة الكورية, أخبار وزارات كوريا, هيئة عامة كورية, سياسات كوريا",
        "lang_name": "العربية",
    },
}

LOCALIZED_POST_COPY: dict[str, dict[str, str]] = {
    "en": {
        "label": "English search version",
            "notice": "This page helps international readers and search engines discover the original Korean article. Use the language selector to read the full article in your preferred language.",
            "original": "Original Korean article",
            "summary": "Korean article summary",
            "keywords": "Related multilingual search keywords",
            "read": "Read the original article",
        },
    "ja": {
        "label": "日本語検索版",
            "notice": "このページは、海外の読者と検索エンジンが韓国語の元記事を見つけやすくするためのページです。全文は言語セレクターで翻訳して読めます。",
            "original": "韓国語の元記事",
            "summary": "韓国語記事の要約",
            "keywords": "関連する多言語検索キーワード",
            "read": "元記事を読む",
        },
    "zh-CN": {
        "label": "中文搜索版本",
            "notice": "本页面用于帮助国际读者和搜索引擎发现原始韩文文章。可使用语言选择器阅读完整译文。",
            "original": "韩文原文",
            "summary": "韩文文章摘要",
            "keywords": "相关多语言搜索关键词",
            "read": "阅读韩文原文",
        },
    "es": {
        "label": "Versión de búsqueda en español",
            "notice": "Esta página ayuda a lectores internacionales y motores de búsqueda a encontrar el artículo original en coreano. Usa el selector de idioma para leerlo traducido.",
            "original": "Artículo original en coreano",
            "summary": "Resumen del artículo en coreano",
            "keywords": "Palabras clave multilingües relacionadas",
            "read": "Leer el artículo original",
        },
    "fr": {
        "label": "Version de recherche en français",
            "notice": "Cette page aide les lecteurs internationaux et les moteurs de recherche à trouver l'article coréen original. Utilisez le sélecteur de langue pour lire la traduction complète.",
            "original": "Article original en coréen",
            "summary": "Résumé de l'article coréen",
            "keywords": "Mots-clés multilingues associés",
            "read": "Lire l'article original",
        },
    "de": {
        "label": "Deutsche Suchversion",
            "notice": "Diese Seite hilft internationalen Leserinnen und Lesern sowie Suchmaschinen, den koreanischen Originalartikel zu finden. Nutzen Sie die Sprachauswahl für die vollständige Übersetzung.",
            "original": "Koreanischer Originalartikel",
            "summary": "Zusammenfassung des koreanischen Artikels",
            "keywords": "Verwandte mehrsprachige Suchbegriffe",
            "read": "Originalartikel lesen",
        },
    "pt": {
        "label": "Versão de busca em português",
            "notice": "Esta página ajuda leitores internacionais e mecanismos de busca a encontrar o artigo original em coreano. Use o seletor de idioma para ler a tradução completa.",
            "original": "Artigo original em coreano",
            "summary": "Resumo do artigo em coreano",
            "keywords": "Palavras-chave multilíngues relacionadas",
            "read": "Ler o artigo original",
        },
    "vi": {
        "label": "Phiên bản tìm kiếm tiếng Việt",
            "notice": "Trang này giúp độc giả quốc tế và công cụ tìm kiếm tìm thấy bài viết gốc bằng tiếng Hàn. Hãy dùng bộ chọn ngôn ngữ để đọc bản dịch đầy đủ.",
            "original": "Bài viết gốc tiếng Hàn",
            "summary": "Tóm tắt bài viết tiếng Hàn",
            "keywords": "Từ khóa tìm kiếm đa ngôn ngữ liên quan",
            "read": "Đọc bài viết gốc",
        },
    "id": {
        "label": "Versi pencarian bahasa Indonesia",
            "notice": "Halaman ini membantu pembaca internasional dan mesin pencari menemukan artikel asli berbahasa Korea. Gunakan pemilih bahasa untuk membaca terjemahan lengkap.",
            "original": "Artikel asli bahasa Korea",
            "summary": "Ringkasan artikel bahasa Korea",
            "keywords": "Kata kunci pencarian multibahasa terkait",
            "read": "Baca artikel asli",
        },
    "th": {
        "label": "เวอร์ชันค้นหาภาษาไทย",
            "notice": "หน้านี้ช่วยให้ผู้อ่านต่างประเทศและเครื่องมือค้นหาพบบทความต้นฉบับภาษาเกาหลี ใช้ตัวเลือกภาษาเพื่ออ่านคำแปลฉบับเต็ม",
            "original": "บทความต้นฉบับภาษาเกาหลี",
            "summary": "สรุปบทความภาษาเกาหลี",
            "keywords": "คำค้นหาหลายภาษาที่เกี่ยวข้อง",
            "read": "อ่านบทความต้นฉบับ",
        },
    "ar": {
        "label": "نسخة بحث عربية",
            "notice": "تساعد هذه الصفحة القراء الدوليين ومحركات البحث على العثور على المقال الكوري الأصلي. استخدم محدد اللغة لقراءة الترجمة الكاملة.",
            "original": "المقال الكوري الأصلي",
            "summary": "ملخص المقال الكوري",
            "keywords": "كلمات بحث متعددة اللغات ذات صلة",
            "read": "قراءة المقال الأصلي",
        },
}

SEARCH_ALIASES: dict[str, tuple[str, ...]] = {
    "핫이슈": ("hot issue", "breaking news", "trend", "local news", "travel", "restaurant", "cafe", "旅游", "旅行", "ニュース", "tendencia"),
    "기술": ("technology", "tech", "it", "gadget", "ai", "software", "device", "科技", "技术", "技術", "tecnologia"),
    "정책": ("policy", "government", "finance", "subsidy", "support", "economy", "政策", "政府", "政策", "politica"),
    "환경": ("environment", "climate", "safety", "disaster", "環境", "気候", "环境", "气候", "medio ambiente"),
    "생활": ("life", "lifestyle", "living", "tips", "benefits", "family", "生活", "暮らし", "vida"),
    "정치": ("politics", "election", "candidate", "pledge", "civic", "政治", "選挙", "politica"),
    "여행": ("travel", "trip", "tour", "tourism", "旅行", "旅游", "viaje"),
    "맛집": ("restaurant", "food", "dining", "place to eat", "グルメ", "餐厅", "comida"),
    "카페": ("cafe", "coffee", "咖啡", "カフェ"),
    "지원금": ("subsidy", "grant", "benefit", "support payment", "补贴", "補助金"),
    "혜택": ("benefit", "discount", "support", "优惠", "特典"),
    "선거": ("election", "vote", "candidate", "選挙", "选举"),
    "공약": ("pledge", "promise", "campaign promise", "公約", "承诺"),
    "보도기사": ("press release", "official release", "government news", "新闻稿", "プレスリリース"),
    "AI": ("artificial intelligence", "machine learning", "生成 ai", "人工智能", "inteligencia artificial"),
    "인공지능": ("ai", "artificial intelligence", "machine learning", "人工智能", "人工知能"),
    "Apple": ("apple", "iphone", "ipad", "mac", "siri"),
    "Rivian": ("rivian", "ev", "electric vehicle", "electric suv"),
    "전기차": ("ev", "electric vehicle", "electric car", "电动车", "電気自動車"),
    "대한민국": ("korea", "south korea", "republic of korea", "韓国", "韩国", "corea"),
    "정부": ("government", "ministry", "public sector", "official", "政府", "政府機関", "gobierno"),
    "공공기관": ("public institution", "public agency", "government agency", "公共機関", "公共机构"),
    "행정안전부": ("ministry of the interior and safety", "mois", "korean interior ministry", "韓国 行政安全部", "韩国行政安全部"),
    "과학기술정보통신부": ("ministry of science and ict", "msit", "science ministry", "ict ministry", "韓国 科学技術情報通信部", "韩国科学技术信息通信部"),
    "재정경제부": ("ministry of economy and finance", "ministry of finance", "mofe", "korean finance ministry", "韓国 財政経済部", "韩国财政经济部"),
    "기획재정부": ("ministry of economy and finance", "ministry of finance", "mofe", "korean finance ministry", "韓国 企画財政部", "韩国企划财政部"),
    "문화체육관광부": ("ministry of culture sports and tourism", "mcst", "culture ministry", "tourism ministry", "韓国 文化体育観光部", "韩国文化体育观光部"),
    "국가유산청": ("korea heritage service", "cultural heritage administration", "khs", "heritage agency", "韓国 国家遺産庁", "韩国国家遗产厅"),
    "국가유산진흥원": ("korea heritage agency", "korea heritage service foundation", "kh", "heritage foundation", "韓国 国家遺産振興院", "韩国国家遗产振兴院"),
    "교육부": ("ministry of education", "education ministry", "韓国 教育部", "韩国教育部"),
    "국토교통부": ("ministry of land infrastructure and transport", "molit", "transport ministry", "land ministry"),
    "보건복지부": ("ministry of health and welfare", "mohw", "health ministry", "welfare ministry"),
    "고용노동부": ("ministry of employment and labor", "moel", "labor ministry", "employment ministry"),
    "외교부": ("ministry of foreign affairs", "mofa", "foreign ministry"),
    "국방부": ("ministry of national defense", "mnd", "defense ministry"),
    "법무부": ("ministry of justice", "justice ministry"),
    "산업통상부": ("ministry of trade industry and energy", "motie", "industry ministry"),
    "중소벤처기업부": ("ministry of smes and startups", "mss", "startup ministry"),
    "환경부": ("ministry of environment", "environment ministry"),
    "기후에너지환경부": ("ministry of climate energy and environment", "climate ministry", "environment ministry"),
    "농림축산식품부": ("ministry of agriculture food and rural affairs", "mafra", "agriculture ministry"),
    "해양수산부": ("ministry of oceans and fisheries", "mof", "oceans ministry", "fisheries ministry"),
    "식품의약품안전처": ("ministry of food and drug safety", "mfds", "food drug safety"),
    "질병관리청": ("korea disease control and prevention agency", "kdca", "disease control agency"),
    "소방청": ("national fire agency", "nfa", "fire agency"),
    "경찰청": ("korean national police agency", "knpa", "police agency"),
    "국민권익위원회": ("anti-corruption and civil rights commission", "acrc", "civil rights commission"),
    "국가보훈부": ("ministry of patriots and veterans affairs", "mpva", "veterans ministry"),
    "원자력안전위원회": ("nuclear safety and security commission", "nssc", "nuclear safety commission"),
}


class StaticSiteBuilder:
    def __init__(
        self,
        posts_dir: Path,
        public_dir: Path,
        site_title: str,
        site_description: str,
        custom_domain: str | None = None,
        categories: list[str] | None = None,
        ga_measurement_id: str | None = None,
        adsense_publisher_id: str | None = None,
        movie_data_path: Path | None = None,
        movie_limit: int | None = None,
        movie_staging: bool = False,
        movie_cache_dir: Path | None = None,
    ) -> None:
        self.posts_dir = posts_dir
        self.public_dir = public_dir
        self.site_title = site_title
        self.site_description = site_description
        self.custom_domain = custom_domain
        self.categories = categories or []
        self.ga_measurement_id = ga_measurement_id
        self.adsense_publisher_id = adsense_publisher_id
        self.movie_data_path = movie_data_path
        self.movie_limit = movie_limit
        self.movie_staging = movie_staging
        self.movie_cache_dir = movie_cache_dir or Path(".cache/movie-pages")
        self.movie_build_stats = {"rendered": 0, "cached": 0}
        self.site_url = f"https://{self.custom_domain.strip()}" if self.custom_domain else "https://briefwave.kr"
        # Every generated post is public. Do not let a deployment environment
        # variable silently cap listings or remove posts from search/sitemaps.
        self.adsense_review_mode = False

    def build(self) -> None:
      if self.public_dir.exists():
        shutil.rmtree(self.public_dir)
      self.public_dir.mkdir(parents=True, exist_ok=True)
      posts = self._load_posts()
      index_posts = self._review_index_posts(posts)
      # Auto-extend nav categories with any category found in posts but not yet listed.
      seen_cats = {p.category for p in index_posts}
      for cat in seen_cats:
          if cat and cat not in self.categories:
              self.categories.append(cat)
      for post in posts:
        self._write_post(post, index_posts)

      self._write_index(index_posts)
      self._write_404(index_posts)
      # generate search index and page
      self._write_search_index(index_posts)
      self._write_product_catalog()
      if self.movie_data_path:
        self._write_movie_pages()
      self._write_search_page(posts)
      self._write_global_government_pages(posts)
      self._write_category_pages(index_posts)
      self._write_static_pages()
      self._write_bid_plan()

      # self._write_dashboard(posts)  # 관리자 전용 — 일반 사용자에게 노출하지 않음
      self._write_feed(index_posts)
      self._write_sitemap(posts, index_posts)
      self._write_css()
      self._write_favicon()
      self._write_robots()
      self._copy_assets()
      self._write_cname()

    def _load_posts(self) -> list[Post]:
        if not self.posts_dir.exists():
            return []
        posts: list[Post] = []
        for path in sorted(self.posts_dir.glob("*.md")):
            try:
                posts.append(self._parse_post(path))
            except InvalidContentData as exc:
                print(f"{exc}: {path.name}")
        return sorted(posts, key=lambda post: post.date, reverse=True)

    def _parse_post(self, path: Path) -> Post:
        raw = path.read_text(encoding="utf-8")
        meta: dict = {}
        body = raw
        if raw.startswith("---"):
            match = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", raw, flags=re.S)
            if not match:
                raise ValueError(f"Unclosed frontmatter in {path}")
            frontmatter = match.group(1)
            body = raw[match.end():]
            try:
                meta = yaml.safe_load(frontmatter) or {}
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid frontmatter YAML in {path}") from exc
        title = self._normalize_generated_title(str(meta.get("title") or path.stem), path.stem)
        if str(meta.get("post_type") or "").upper() == "INVALID_DATA":
            raise InvalidContentData("Skip: LLM returned INVALID_DATA")
        if is_legacy_junk_post(title, path.stem, body):
            raise InvalidContentData("Skip: Legacy monthly junk post")
        date = self._parse_date(str(meta.get("date") or datetime.now().isoformat()))
        _cat_map = {"tech": "기술", "living": "생활", "finance": "정책", "local": "핫이슈"}
        category = str(meta.get("category") or "생활")
        category = _cat_map.get(category, category)
        tags = [str(tag) for tag in meta.get("tags", [])]
        quality_score = self._safe_float(meta.get("quality_score"), 0.0)
        raw_cover_image = str(meta.get("cover_image") or "")
        body = self._strip_generated_body_marker(body)
        body = self._strip_leading_image(body)
        body = self._normalize_body_markdown(body)
        word_count = self._word_count(body)
        body_html = markdown.markdown(
            body,
            extensions=["tables", "fenced_code", "toc"],
            output_format="html5",
        )
        # wrap tables for horizontal scroll on mobile
        body_html = body_html.replace("<table>", '<div class="table-wrap"><table>').replace("</table>", "</table></div>")
        body_html = self._stabilize_content_images(body_html)
        excerpt = self._excerpt(body)
        cover_image = raw_cover_image
        if not cover_image or "picsum.photos" in cover_image:
            cover_image = self._fallback_cover_image(title, category, tags, path.stem)
        return Post(
            title=title,
            date=date,
            category=category,
            tags=tags,
            slug=path.stem,
            excerpt=excerpt,
            body_html=body_html,
            cover_image=cover_image,
            cover_image_alt=str(meta.get("cover_image_alt") or f"{title} 관련 대표 이미지"),
            author=str(meta.get("author") or self._author_for_slug(path.stem)),
            source_links=self._extract_source_links(body),
            word_count=word_count,
            quality_score=quality_score,
        )

    @staticmethod
    def _normalize_generated_title(value: str, fallback: str) -> str:
        """Keep model response labels from leaking an entire article into the title."""
        title = re.sub(r"\s+", " ", value).strip()
        marker = re.search(
            r"(?i)(?:\*{0,2}\s*)?(?:EXCERPT|SUMMARY|BODY|요약|본문)\s*:\s*(?:\*{0,2})?",
            title,
        )
        if marker:
            title = title[: marker.start()].strip()
        title = re.sub(
            r"(?i)^(?:\*{0,2}\s*)?(?:TITLE|제목)\s*:\s*(?:\*{0,2}\s*)?",
            "",
            title,
        )
        title = title.strip(" \t\r\n*_`#\"'")
        return title or fallback

    @staticmethod
    def _strip_generated_body_marker(body: str) -> str:
        """Remove response-format labels and dangling Markdown left by an LLM."""
        cleaned = re.sub(
            r"\A\s*(?:\*{0,2}\s*)?(?:BODY|본문)\s*:\s*(?:\*{0,2}\s*)?",
            "",
            body,
            count=1,
            flags=re.I,
        )
        return re.sub(r"\A\s*(?:\*{1,3}|_{1,3})\s*(?:\r?\n)+", "", cleaned, count=1)

    @staticmethod
    def _safe_float(value: object, default: float = 0.0) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _word_count(markdown_text: str) -> int:
        return len(re.findall(r"[가-힣A-Za-z0-9]+", markdown_text))

    def _is_automated_feed_post(self, post: Post) -> bool:
        automated_prefixes = (
            "krgov-",
            "mois-",
            "msit-",
            "mofe-",
            "mcst-",
            "khs-",
            "kh-",
            "usgov-",
            "narabid-",
        )
        return (
            post.slug.startswith(automated_prefixes)
            or any(tag in post.tags for tag in ("보도기사", "보도자료", "입찰공고"))
            or "보도자료" in post.excerpt
            or "보도자료" in post.body_html
            or any(self._is_public_agency_source(url) for _label, url in (post.source_links or []))
        )

    @staticmethod
    def _is_public_agency_source(url: str) -> bool:
        host = urlsplit(url).netloc.lower().removeprefix("www.")
        if not host:
            return False
        if "korea.kr" in host:
            return True
        return host.endswith(".go.kr")

    def _is_review_index_post(self, post: Post) -> bool:
        return True

    def _review_index_posts(self, posts: list[Post]) -> list[Post]:
        return posts

    def _slugify(self, value: str) -> str:
        normalized = value.strip().lower()
        return re.sub(r"[^\w가-힣-]+", "-", normalized).strip("-") or "category"

    def _page_url(self, filename: str) -> str:
        if filename == "index.html":
            return self.site_url + "/"
        encoded_filename = quote(filename, safe="/%")
        return f"{self.site_url}/{encoded_filename}"

    def _absolute_url(self, value: str) -> str:
        if not value:
            return ""
        if value.startswith(("http://", "https://")):
            return value
        return f"{self.site_url}/{value.lstrip('./')}"

    @staticmethod
    def _home_href(prefix: str = "./") -> str:
        return prefix if prefix.endswith("/") else f"{prefix}/"

    def _navigation_categories(self) -> list[str]:
        """Merge the site-wide GNB with page-local categories without shrinking it."""
        return list(dict.fromkeys([*GLOBAL_NAV_CATEGORIES, *self.categories]))

    def _category_nav_href(self, category: str, prefix: str) -> str:
        if category == "영화":
            return f"{prefix}netflix/index.html"
        return f"{prefix}category-{self._slugify(category)}.html"

    def _nav_html(self, active: str | None = None, prefix: str = "./") -> str:
        home_href = self._home_href(prefix)
        items = [
            f'<a href="{home_href}" class="' + ("active" if active == "홈" else "") + '">홈</a>'
        ]
        for category in self._navigation_categories():
            href = self._category_nav_href(category, prefix)
            active_class = "active" if active == category else ""
            items.append(f'<a href="{href}" class="{active_class}">{html.escape(category)}</a>')
        return '<nav class="site-nav">' + "".join(items) + '</nav>'

    def _footer_category_links(self, prefix: str = "./") -> str:
        categories = self._navigation_categories()
        links = "\n".join(
            f'        <a href="{self._category_nav_href(category, prefix)}">{html.escape(category)}</a>'
            for category in categories
        )
        return f"""      <nav class="footer-category-links" aria-label="주요 카테고리">
{links}
      </nav>"""

    def _breadcrumb_html(self, items: list[tuple[str, str]]) -> str:
        if len(items) < 2:
            return ""
        parts: list[str] = []
        last_index = len(items) - 1
        for idx, (label, href) in enumerate(items):
            if idx == last_index:
                parts.append(f'<li><span aria-current="page">{html.escape(label)}</span></li>')
            else:
                parts.append(f'<li><a href="{html.escape(href)}">{html.escape(label)}</a></li>')
        return '<nav class="breadcrumb" aria-label="탐색 경로"><ol>' + "".join(parts) + "</ol></nav>"

    def _breadcrumb_schema(self, items: list[tuple[str, str]]) -> dict:
        def schema_url(href: str) -> str:
            absolute = self._absolute_url(href)
            parts = urlsplit(absolute)
            encoded_path = quote(parts.path, safe="/%")
            return urlunsplit((parts.scheme, parts.netloc, encoded_path, parts.query, parts.fragment))

        return {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": idx,
                    "name": label,
                    "item": schema_url(href),
                }
                for idx, (label, href) in enumerate(items, start=1)
            ],
        }

    def _document_title(self, title: str) -> str:
        if title == self.site_title or title.endswith(f" - {self.site_title}"):
            return title
        return f"{title} - {self.site_title}"

    def _language_switcher_html(self) -> str:
        options = "\n".join(
            f'            <option value="{html.escape(code)}">{html.escape(label)}</option>'
            for code, label in LANGUAGE_OPTIONS
        )
        return f"""<div class="language-switcher">
          <select id="language-select" aria-label="Language">
{options}
          </select>
          <div id="google_translate_element" class="translate-host" aria-hidden="true"></div>
        </div>"""

    def _category_page_filename(self, category: str) -> str:
        return f"category-{self._slugify(category)}.html"

    @staticmethod
    def _language_dir(code: str) -> str:
        return code.lower()

    def _localized_post_filename(self, post: Post, lang: str) -> str:
        if lang == "ko":
            return f"{post.slug}.html"
        return f"{self._language_dir(lang)}/{post.slug}.html"

    def _post_alternate_urls(self, post: Post) -> dict[str, str]:
        canonical = self._page_url(self._localized_post_filename(post, "ko"))
        return {"ko": canonical, "x-default": canonical}

    @staticmethod
    def _author_for_slug(slug: str) -> str:
        digest = hashlib.sha256(slug.encode("utf-8")).hexdigest()
        return AUTHOR_NAMES[int(digest[:8], 16) % len(AUTHOR_NAMES)]

    _INSTITUTION_VISUALS: dict[str, str] = {
        "행정안전부": "government administration building",
        "과학기술정보통신부": "science technology research laboratory",
        "재정경제부": "economy finance chart government",
        "문화체육관광부": "culture arts tourism",
        "국가유산청": "korean heritage palace architecture",
        "국가유산진흥원": "traditional korean culture heritage",
    }

    # 기술 카테고리 폴백이 단일 쿼리로 수렴하지 않도록 다양한 후보 유지
    _TECH_FALLBACK_POOL: tuple[str, ...] = (
        "smartphone screen modern minimal",
        "laptop computer workspace bright",
        "artificial intelligence neural abstract",
        "circuit board electronics close",
        "software developer code screen",
        "cloud network server datacenter",
        "wireless device bluetooth minimal",
        "wearable smartwatch fitness tech",
        "gaming controller console modern",
        "electric vehicle autonomous future",
        "drone aerial modern tech",
        "robot automation industrial future",
        "satellite space science orbit",
        "microscope science laboratory research",
        "fiber optic cable network light",
        "touchscreen display interface digital",
    )

    _BLOCKED_FALLBACK_COVERS: set[str] = {
        "https://loremflickr.com/1200/630/travel%2Cdestination%2Clandmark%2Cwalking%2Cbusan?lock=9039",
        "https://loremflickr.com/1200/630/travel%2Cdestination%2Clandmark%2Cwalking%2Cjeju?lock=6697",
    }

    def _fallback_cover_image(self, title: str, category: str, tags: list[str], slug: str) -> str:
        # for press release posts, inject institution-specific visual terms
        institution_query = ""
        for tag in tags:
            if tag in self._INSTITUTION_VISUALS:
                institution_query = self._INSTITUTION_VISUALS[tag]
                break
        keyword_input = " ".join(tags) + " " + institution_query
        query = ImageAgent.visual_query(keyword_input, category, title)
        # if still generic fallback, use institution visual directly
        if institution_query and query in ("finance policy documents",):
            query = institution_query
        # 기술 카테고리 전용 폴백: 카테고리 기본값으로 수렴하면 slug로 다양화
        if category in ("기술", "tech") and query == "technology innovation circuit abstract":
            idx = int(hashlib.md5(slug.encode("utf-8")).hexdigest()[:4], 16) % len(self._TECH_FALLBACK_POOL)
            query = self._TECH_FALLBACK_POOL[idx]
        seed_input = f"{slug}-{query}"
        seed = hashlib.md5(seed_input.encode("utf-8")).hexdigest()[:12]
        return f"https://picsum.photos/seed/{seed}/1200/630"

    @staticmethod
    def _page_href(page: int, base: str = "index.html") -> str:
        if page == 1 and base == "index.html":
            return "./"
        return base if page == 1 else f"page{page}.html"

    @staticmethod
    def _cat_page_href(page: int, cat_base: str) -> str:
        return cat_base if page == 1 else f"{cat_base[:-5]}-{page}.html"

    def _pagination_html(self, page: int, total_pages: int,
                         cat_base: str | None = None) -> str:
        """공통 페이지네이션 HTML. cat_base가 있으면 카테고리용, 없으면 홈용."""
        if total_pages <= 1:
            return ""
        def href(p: int) -> str:
            return self._cat_page_href(p, cat_base) if cat_base else self._page_href(p)
        nav: list[str] = []
        if page > 1:
            nav.append(f'<a class="prev" href="./{href(page-1)}">← 이전</a>')
        win_start = max(1, min(page - 3, total_pages - 6))
        win_end = min(total_pages, win_start + 6)
        pages_html = []
        for p in range(win_start, win_end + 1):
            if p == page:
                pages_html.append(f'<strong class="current">{p}</strong>')
            else:
                pages_html.append(f'<a href="./{href(p)}">{p}</a>')
        nav.append('<span class="pages">' + ' '.join(pages_html) + '</span>')
        if page < total_pages:
            nav.append(f'<a class="next" href="./{href(page+1)}">다음 →</a>')
        return '<nav class="pagination">' + "\n".join(nav) + '</nav>'

    @staticmethod
    def _strip_leading_image(markdown_text: str) -> str:
        return re.sub(r"^\s*!\[[^\]]*\]\([^)]+\)\s*", "", markdown_text, count=1)

    @staticmethod
    def _normalize_body_markdown(markdown_text: str) -> str:
        match = re.fullmatch(
            r"\s*```(?:markdown|md)?[ \t]*\r?\n(.*?)\r?\n```[ \t]*\s*",
            markdown_text,
            flags=re.S | re.I,
        )
        if match:
            return match.group(1).strip() + "\n"
        return markdown_text

    @staticmethod
    def _stabilize_content_images(body_html: str) -> str:
        """Reserve 16:9 space for non-hero editorial images before they load."""

        def add_dimensions(match: re.Match[str]) -> str:
            tag = match.group(0)
            additions: list[str] = []
            if not re.search(r"\swidth=", tag, flags=re.I):
                additions.append('width="1200"')
            if not re.search(r"\sheight=", tag, flags=re.I):
                additions.append('height="675"')
            if not re.search(r"\sloading=", tag, flags=re.I):
                additions.append('loading="lazy"')
            if not re.search(r"\sdecoding=", tag, flags=re.I):
                additions.append('decoding="async"')
            if not additions:
                return tag
            return tag[:-1].rstrip() + " " + " ".join(additions) + ">"

        return re.sub(r"<img\b[^>]*>", add_dimensions, body_html, flags=re.I)

    @staticmethod
    def _display_author(post: Post) -> str:
        if any(tag in post.tags for tag in ("보도자료", "보도기사")) and post.author:
            return f"자료: {post.author} · 편집: 브리핑웨이브"
        return "브리핑웨이브 편집팀"

    @staticmethod
    def _author_avatar(label: str) -> str:
        match = re.search(r"[가-힣A-Za-z0-9]", label)
        return match.group(0) if match else "브"

    @staticmethod
    def _image_src_for_width(source: str, width: int) -> str:
        if not source or "images.unsplash.com" not in source:
            return source
        if "w=" in source:
            return re.sub(r"([?&])w=\d+", lambda match: f"{match.group(1)}w={width}", source)
        separator = "&" if "?" in source else "?"
        return f"{source}{separator}w={width}"

    def _write_post(self, post: Post, posts: list[Post]) -> None:
        alternates = self._post_alternate_urls(post)
        review_indexed = self._is_review_index_post(post)
        cover_html = ""
        if post.cover_image:
            cover_src = self._image_src_for_width(post.cover_image, 1200)
            primary_keyword = next((tag for tag in post.tags if tag.strip()), post.category)
            cover_alt = f"{post.title} - {primary_keyword} 핵심 내용 요약 이미지"
            cover_html = (
                f'<img class="cover" src="{html.escape(cover_src)}" '
                f'alt="{html.escape(cover_alt)}" width="1200" height="675" '
                'loading="eager" fetchpriority="high" decoding="async">'
            )
        ad_slot = self._ad_slot() if review_indexed else ""
        display_author = self._display_author(post)
        reader_faq_items = self._reader_faq_items(post)
        reader_context_html = self._reader_context_html(post, reader_faq_items)
        semantic_body_html = self._semantic_body_html(post)
        source_links_html = self._source_links_html(post)
        related_html = self._related_posts_html(post, posts)
        editorial_note = self._editorial_note_html(post)
        product_link_html = self._product_link_html(post)
        breadcrumb_items = [
            ("홈", "./"),
            (post.category, f"./{self._category_page_filename(post.category)}"),
            (post.title, f"./{post.slug}.html"),
        ]
        breadcrumb_html = self._breadcrumb_html(breadcrumb_items)
        bid_plan = ""
        if 'class="bid-card-grid"' in semantic_body_html:
            bid_plan = (
                '<p><a class="bid-plan-link" href="./bid-plan.html">입찰 준비 타임라인 열기 →</a></p>'
                '<script src="./bid-plan.js" defer></script>'
            )
        content = f"""
        <article class="post">
          {breadcrumb_html}
          {cover_html}
          <header>
            <p class="meta">{html.escape(post.category)} · {post.date:%Y-%m-%d}</p>
            <h1>{html.escape(post.title)}</h1>
            <div class="byline">
              <span class="author-avatar" aria-hidden="true">{html.escape(self._author_avatar(display_author))}</span>
              <span>{html.escape(display_author)}</span>
            </div>
            <div class="tags">{self._tag_html(post.tags)}</div>
          </header>
          {bid_plan}
          <div class="content">{semantic_body_html}</div>
          {product_link_html}
          {reader_context_html}
          {source_links_html}
          {editorial_note}
          {related_html}
          {ad_slot}
        </article>
        """
        self._write_html(
            f"{post.slug}.html",
            post.title,
            content,
            active=post.category,
            page_url=self._page_url(f"{post.slug}.html"),
            description=post.excerpt,
            og_image=post.cover_image,
            og_type="article",
            meta_extra=self._article_meta_tags(post),
            robots="index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1"
            if review_indexed else "noindex,follow",
            structured_data=[
                self._news_article_schema(post),
                self._breadcrumb_schema(breadcrumb_items),
                self._faq_schema(reader_faq_items),
            ],
            alternate_urls=alternates,
            monetize=review_indexed,
        )
        # 애드센스 심사 전에는 얇은 언어별 복제 페이지를 만들지 않는다.
        # 다국어 독자 경험은 상단 번역 선택기로 제공하고, 검색 색인용 다국어 포스트는
        # 전체 본문 번역 품질을 확보한 뒤 별도 생성하는 편이 안전하다.

    _PRODUCT_GENERIC_TOKENS = {
        "생활", "건강", "상품", "추천", "정보", "지원", "신청", "관련", "오늘", "사용", "위한",
    }

    def _select_products(self, post: Post, limit: int = 5) -> list[ProductLink]:
        if not PRODUCT_LINKS:
            raise RuntimeError("토스쇼핑 상품 풀이 비어 있어 포스팅 상품 위젯을 만들 수 없습니다.")

        searchable = " ".join((post.title, " ".join(post.tags), post.excerpt)).lower()
        article_tokens = {
            token for token in re.findall(r"[가-힣a-z0-9]{2,}", searchable)
            if token not in self._PRODUCT_GENERIC_TOKENS
        }
        ranked: list[tuple[float, int, ProductLink]] = []
        for product in PRODUCT_LINKS:
            product_tokens = {
                token
                for token in (
                    {keyword.lower() for keyword in product.keywords}
                    | set(re.findall(r"[가-힣a-z0-9]{2,}", product.name.lower()))
                )
                if token not in self._PRODUCT_GENERIC_TOKENS
            }
            union = article_tokens | product_tokens
            similarity = len(article_tokens & product_tokens) / len(union) if union else 0.0
            tie_breaker = int(
                hashlib.md5(f"{post.slug}:{product.url}".encode("utf-8")).hexdigest()[:8],
                16,
            )
            ranked.append((similarity, tie_breaker, product))

        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in ranked[: max(1, limit)]]

    def _select_product(self, post: Post) -> ProductLink | None:
        products = self._select_products(post, limit=1)
        return products[0] if products else None

    @staticmethod
    def _product_description(product: ProductLink) -> str:
        keywords = {keyword.lower() for keyword in product.keywords}
        if keywords & {"영양제", "오메가3", "유산균", "비타민", "관절", "혈행", "혈당", "혈압"}:
            return "건강 관리 루틴에 더하기 전, 섭취 방법과 구성 수량을 비교해 보기 좋은 상품입니다."
        if keywords & {"뷰티", "스킨케어", "화장품", "헤어", "피부", "모발"}:
            return "용량과 사용 부위를 살펴보고 자신의 관리 방식에 맞는지 비교해 볼 수 있는 상품입니다."
        if keywords & {"청소", "세탁", "가전", "생활"}:
            return "일상 관리의 번거로움을 줄이는 데 도움이 될지 기능과 구성을 확인해 볼 만한 상품입니다."
        if keywords & {"의류", "패션", "여성"}:
            return "소재와 사이즈, 활용 장면을 확인해 데일리 아이템으로 비교해 볼 만한 상품입니다."
        if keywords & {"식품", "요리", "간편식", "과일", "농산물", "고기", "해산물"}:
            return "구성 용량과 조리·보관 방법을 확인해 식탁 준비에 활용할지 비교해 볼 만한 상품입니다."
        return "상세 구성과 활용 방법을 확인한 뒤 필요에 맞는지 비교해 볼 수 있는 상품입니다."

    @staticmethod
    def _product_recommendation_reason(product: ProductLink, post: Post) -> str:
        article_text = " ".join(
            (post.title, " ".join(post.tags), post.excerpt, post.body_html)
        ).lower()
        matched = [
            keyword
            for keyword in product.keywords
            if len(keyword) >= 2 and keyword.lower() in article_text
        ]
        if matched:
            topics = "·".join(dict.fromkeys(matched[:2]))
            return f"{topics} 관련 상품의 실시간 가격과 구매 조건을 토스쇼핑에서 확인할 수 있습니다."
        return "토스쇼핑 인기 상품 풀에서 오늘 확인할 상품을 선정했습니다."

    def _product_link_html(
        self,
        post: Post,
        asset_prefix: str = "./",
        bridge_heading: str | None = None,
        bridge_description: str | None = None,
    ) -> str:
        products = self._select_products(post)
        product = products[0]
        candidates = [item.cache_key for item in products]
        candidates_json = json.dumps(candidates, ensure_ascii=False).replace("<", "\\u003c")
        card = self._product_card_html(product, self._product_recommendation_reason(product, post))
        return (
            f'<div class="product-rotation" data-product-rotation="{html.escape(post.slug)}" '
            f'data-product-catalog="{html.escape(asset_prefix)}product-catalog.json">'
            f'{self._product_bridge_html(post, bridge_heading, bridge_description)}{card}'
            f'<script type="application/json" class="product-rotation-candidates">{candidates_json}</script>'
            '</div>'
        )

    def _write_movie_pages(self) -> None:
        """Render validated movie pages with a persistent, content-addressed cache."""
        assert self.movie_data_path is not None
        movies = load_movies(
            self.movie_data_path,
            staging=self.movie_staging,
            limit=self.movie_limit,
        )
        if self.movie_staging and len(movies) != 10:
            raise ValueError(f"movie canary must contain exactly 10 pages, got {len(movies)}")

        template_path = Path(__file__).with_name("templates") / "movie-post.html"
        template_text = template_path.read_text(encoding="utf-8")
        product_version = "|".join(f"{item.name}:{item.url}" for item in PRODUCT_LINKS)
        shell_version = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        build_context = "|".join(
            (
                self.site_title,
                self.site_url,
                self.ga_measurement_id or "",
                self.adsense_publisher_id or "",
                shell_version,
            )
        )
        version = hashlib.sha256((template_text + product_version + build_context).encode("utf-8")).hexdigest()
        mode = "staging" if self.movie_staging else "production"
        cache_dir = self.movie_cache_dir / mode
        cache_dir.mkdir(parents=True, exist_ok=True)

        jobs: list[tuple[MovieRecord, str, Path, Path]] = []
        for movie in movies:
            poster_source, poster_name = self._movie_poster_asset(movie)
            poster_target = self.public_dir / "assets" / "movies" / poster_name
            poster_target.parent.mkdir(parents=True, exist_ok=True)
            if not poster_target.exists():
                shutil.copy2(poster_source, poster_target)
            filename = f"staging/movies/{movie.slug}.html" if self.movie_staging else f"movies/{movie.slug}.html"
            cache_path = cache_dir / f"{movie.slug}.html"
            digest_path = cache_dir / f"{movie.slug}.sha256"
            digest = hashlib.sha256(f"movie-v2:{version}:{movie.fingerprint}".encode("utf-8")).hexdigest()
            target = self.public_dir / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            if cache_path.exists() and digest_path.exists() and digest_path.read_text().strip() == digest:
                shutil.copy2(cache_path, target)
                self.movie_build_stats["cached"] += 1
            else:
                jobs.append((movie, filename, cache_path, digest_path))

        workers = max(1, min(self._env_int("MOVIE_BUILD_WORKERS", os.cpu_count() or 4), 12))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            list(executor.map(lambda job: self._render_movie_job(job, template_text, version), jobs))
        self.movie_build_stats["rendered"] += len(jobs)
        self._write_movie_hub(movies)

    @staticmethod
    def _movie_poster_asset(movie: MovieRecord) -> tuple[Path, str]:
        poster_source = Path(movie.poster_path)
        if not poster_source.is_absolute():
            poster_source = Path.cwd() / poster_source
        if not poster_source.exists():
            raise FileNotFoundError(f"movie poster not found: {poster_source}")
        poster_hash = hashlib.sha256(poster_source.read_bytes()).hexdigest()[:12]
        return poster_source, f"{poster_hash}-{poster_source.name}"

    def _render_movie_job(
        self,
        job: tuple[MovieRecord, str, Path, Path],
        template_text: str,
        version: str,
    ) -> None:
        movie, filename, cache_path, digest_path = job
        asset_prefix = "../../" if self.movie_staging else "../"
        _poster_source, poster_name = self._movie_poster_asset(movie)
        poster_public_path = f"assets/movies/{poster_name}"

        review_cards = "".join(
            '<blockquote class="movie-review-card"><p>'
            f'{html.escape(review)}'
            '</p><footer>검증된 관람객 리뷰 발췌</footer></blockquote>'
            for review in movie.reviews[:6]
        )
        runtime = (
            f'<div><dt>상영시간</dt><dd>{movie.runtime_minutes}분</dd></div>'
            if movie.runtime_minutes else ""
        )
        fixture_notice = (
            '<aside class="movie-fixture-notice" role="note">카나리 배포 검증용 가상 영화 데이터입니다. 검색엔진에 색인되지 않습니다.</aside>'
            if movie.is_fixture else ""
        )
        movie_facts = [
            f"개봉일: {movie.release_date}",
            f"감독: {movie.director}",
            f"장르: {', '.join(movie.genres)}",
        ]
        if movie.runtime_minutes:
            movie_facts.append(f"상영시간: {movie.runtime_minutes}분")
        key_facts = (
            '<section class="movie-section key-facts" aria-labelledby="movie-key-facts">'
            '<h2 id="movie-key-facts">핵심 팩트 (Key Facts)</h2><ul>'
            + "".join(f"<li>{html.escape(fact)}</li>" for fact in movie_facts)
            + "</ul></section>"
        )
        product_post = Post(
            title=movie.title,
            date=datetime.fromisoformat(movie.release_date),
            category="영화",
            tags=[*movie.genres, "영화", "리뷰"],
            slug=f"movie-{movie.slug}",
            excerpt=movie.synopsis[:160],
            body_html=f"<p>{html.escape(movie.synopsis)}</p>",
        )
        breadcrumb_items = [
            ("홈", asset_prefix),
            ("영화", f"{asset_prefix}{'staging/' if self.movie_staging else ''}movies/index.html"),
            (movie.title, f"{asset_prefix}{filename}"),
        ]
        content = Template(template_text).substitute(
            breadcrumb=self._breadcrumb_html(breadcrumb_items),
            fixture_notice=fixture_notice,
            poster_src=f"{asset_prefix}{poster_public_path}",
            poster_alt=html.escape(f"{movie.title} - {', '.join(movie.genres[:2]) or '영화'} 핵심 내용 요약 이미지"),
            release_date=html.escape(movie.release_date),
            title=html.escape(movie.title),
            director=html.escape(movie.director),
            genres=html.escape(", ".join(movie.genres) or "장르 정보 없음"),
            cast=html.escape(", ".join(movie.cast) or "출연 정보 없음"),
            runtime=runtime,
            key_facts=key_facts,
            synopsis=html.escape(movie.synopsis),
            review_cards=review_cards,
            spoiler_summary=html.escape(movie.spoiler_summary),
            image_license=html.escape(movie.image_license),
            image_source_url=html.escape(movie.image_source_url),
            product_widget=self._product_link_html(product_post, asset_prefix=asset_prefix),
        )
        page_url = self._page_url(filename)
        movie_schema: dict[str, object] = {
            "@context": "https://schema.org",
            "@type": "Movie",
            "name": movie.title,
            "description": movie.synopsis,
            "image": self._absolute_url(poster_public_path),
            "dateCreated": movie.release_date,
            "genre": list(movie.genres),
            "director": {"@type": "Person", "name": movie.director},
            "actor": [{"@type": "Person", "name": actor} for actor in movie.cast],
            "inLanguage": "ko-KR",
        }
        if movie.runtime_minutes:
            movie_schema["duration"] = f"PT{movie.runtime_minutes}M"
        spoiler_faq = self._faq_schema([
            (f"{movie.title}의 스포일러 포함 줄거리는 어떻게 전개되나요?", movie.spoiler_summary),
        ])
        self._write_html(
            filename,
            movie.title,
            content,
            active="영화",
            page_url=page_url,
            description=movie.synopsis[:160],
            og_image=poster_public_path,
            og_type="video.movie",
            robots="noindex,follow" if self.movie_staging else "index,follow,max-image-preview:large",
            structured_data=[movie_schema, spoiler_faq],
            alternate_urls={"ko": page_url, "x-default": page_url},
            asset_prefix=asset_prefix,
            monetize=True,
            og_image_width=800,
            og_image_height=1200,
        )
        shutil.copy2(self.public_dir / filename, cache_path)
        digest = hashlib.sha256(f"movie-v2:{version}:{movie.fingerprint}".encode()).hexdigest()
        digest_path.write_text(digest + "\n", encoding="utf-8")

    def _write_movie_hub(self, movies: list[MovieRecord]) -> None:
        prefix = "../../" if self.movie_staging else "../"
        filename = "staging/movies/index.html" if self.movie_staging else "movies/index.html"
        cards = "".join(
            f'<li><a href="./{html.escape(movie.slug)}.html">{html.escape(movie.title)}</a></li>'
            for movie in movies
        )
        notice = "<p>카나리 품질 검증용 페이지 10건입니다.</p>" if self.movie_staging else ""
        content = (
            '<section class="post movie-hub"><nav class="breadcrumb" aria-label="탐색 경로"><ol>'
            f'<li><a href="{prefix}">홈</a></li><li><span aria-current="page">영화</span></li></ol></nav>'
            f'<h1>영화 포스팅</h1>{notice}<ul>{cards}</ul></section>'
        )
        url = self._page_url(filename)
        self._write_html(
            filename,
            "영화 포스팅",
            content,
            page_url=url,
            robots="noindex,follow" if self.movie_staging else "index,follow",
            alternate_urls={"ko": url, "x-default": url},
            asset_prefix=prefix,
        )

    @staticmethod
    def _product_bridge_html(
        post: Post,
        heading_override: str | None = None,
        description_override: str | None = None,
    ) -> str:
        plain_body = re.sub(r"<[^>]+>", " ", post.body_html)
        context = " ".join((post.title, post.category, " ".join(post.tags), post.excerpt, plain_body))
        template = classify_press_template(post.title, context)
        is_actionable = template == "ACTIONABLE" and post.category in {"생활", "정책", "환경"}
        if heading_override and description_override:
            heading = heading_override
            description = description_override
        elif is_actionable:
            heading = "🛒 [가계부 절약] 정책 혜택과 함께 챙기는 알뜰 실속 핫딜"
            description = "가계 부담을 덜어드리기 위해 토스쇼핑의 인기 생필품 특가를 모았습니다."
        else:
            heading = "🎁 [브리핑웨이브 추천] 일상 속 가치를 더하는 실시간 핫딜"
            description = "공공 소식과 함께 일상에서 만족도가 높은 검증된 가성비 상품을 엄선했습니다."
        return (
            '<div class="product-bridge-copy">'
            f'<strong>{html.escape(heading)}</strong>'
            f'<span>{html.escape(description)}</span>'
            '</div>'
        )

    def _write_netflix_post(self, record: NetflixRecord, *, dry_run: bool) -> None:
        """Render one validated Netflix page inside a multiprocessing worker."""
        template_path = Path(__file__).with_name("templates") / "netflix-post.html"
        template_text = template_path.read_text(encoding="utf-8")
        filename = record.output_path(dry_run=dry_run)
        asset_prefix = "../../../../" if dry_run else "../../../"
        page_url = self._page_url(filename)
        breadcrumb_items = [
            ("홈", asset_prefix),
            ("넷플릭스", f"{asset_prefix}search.html?q={quote('넷플릭스')}"),
            (record.genre, f"{asset_prefix}search.html?q={quote(record.genre)}"),
            (record.title, f"{asset_prefix}{filename}"),
        ]
        characters = "".join(
            f"<li><strong>{html.escape(name)}</strong><span>{html.escape(relationship)}</span></li>"
            for name, relationship in record.characters
        )
        viewing_points = "".join(f"<li>{html.escape(item)}</li>" for item in record.viewing_points)
        strengths = "".join(f"<li>{html.escape(item)}</li>" for item in record.review_strengths)
        weaknesses = "".join(f"<li>{html.escape(item)}</li>" for item in record.review_weaknesses)
        review_cards = "".join(
            '<blockquote class="review-card">'
            f'<p>{html.escape(review)}</p>'
            '<cite>실관람객 리뷰</cite>'
            '</blockquote>'
            for review in record.reviews[:3]
        )
        rating_percent = max(0.0, min(100.0, record.rating / 5 * 100))
        rating_label = f"{record.rating:.1f} / 5.0"
        rating_component = (
            f'<div class="netflix-star-rating" role="img" aria-label="관람객 평점 {rating_label}">'
            '<span class="netflix-stars" aria-hidden="true">'
            '<span class="netflix-stars-base">★★★★★</span>'
            f'<span class="netflix-stars-fill" style="width:{rating_percent:.0f}%">★★★★★</span>'
            '</span>'
            f'<strong>{rating_label}</strong>'
            '</div>'
        )
        trailer_section = (
            '<section class="movie-section netflix-trailer" aria-labelledby="netflix-trailer-title">'
            '<h2 id="netflix-trailer-title">공식 예고편</h2>'
            '<div class="netflix-video-frame">'
            f'<iframe src="https://www.youtube.com/embed/{html.escape(record.youtube_key, quote=True)}" '
            f'title="{html.escape(record.title, quote=True)} 공식 예고편" loading="lazy" '
            'referrerpolicy="strict-origin-when-cross-origin" '
            'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
            'allowfullscreen></iframe>'
            '</div></section>'
        )
        fixture_notice = (
            '<aside class="movie-fixture-notice" role="note">50건 병렬 빌드 검증용 가상 데이터입니다. 검색엔진에 색인되지 않습니다.</aside>'
            if record.is_fixture else ""
        )
        netflix_facts = [
            f"공개 연도: {record.year}년",
            f"장르·시청 등급: {record.genre} · {record.age_rating}",
            f"회차·러닝타임: {record.episodes_runtime}",
            f"연출: {record.director}",
        ]
        key_facts = (
            '<section class="movie-section key-facts" aria-labelledby="netflix-key-facts">'
            '<h2 id="netflix-key-facts">핵심 팩트 (Key Facts)</h2><ul>'
            + "".join(f"<li>{html.escape(fact)}</li>" for fact in netflix_facts)
            + "</ul></section>"
        )
        product_post = Post(
            title=f"{record.title} 넷플릭스 정주행",
            date=datetime.fromisoformat(record.updated_at),
            category="영화",
            tags=[record.genre, "넷플릭스", "정주행", "간식", "홈시네마"],
            slug=f"netflix-{record.slug}",
            excerpt=f"{record.title} 시청 전 확인할 작품 정보와 관람객 반응",
            body_html=f"<p>{html.escape(record.synopsis)}</p>",
        )
        product_widget = self._product_link_html(
            product_post,
            asset_prefix=asset_prefix,
            bridge_heading="📺 [정주행 필수템] 넷플릭스 몰아보기를 위한 실속 가성비 핫딜",
            bridge_description="밤샘 정주행의 몰입감을 높여줄 간식 특가와 편안한 시청 환경을 만들어줄 홈시네마 추천 아이템을 확인해 보세요.",
        )
        content = Template(template_text).substitute(
            breadcrumb=self._breadcrumb_html(breadcrumb_items),
            fixture_notice=fixture_notice,
            poster_url=html.escape(record.poster_url),
            poster_alt=html.escape(f"{record.title} - {record.genre} 핵심 내용 요약 이미지"),
            year=record.year,
            title=html.escape(record.title),
            rating_component=rating_component,
            genre_rating=html.escape(record.age_rating),
            episodes_runtime=html.escape(record.episodes_runtime),
            casting_direction=html.escape(f"{', '.join(record.cast[:4])} · 연출 {record.director}"),
            trailer_section=trailer_section,
            key_facts=key_facts,
            synopsis=html.escape(record.synopsis),
            characters=characters,
            viewing_points=viewing_points,
            ending_analysis=html.escape(record.ending_analysis),
            strengths=strengths,
            weaknesses=weaknesses,
            review_cards=review_cards,
            source_url=html.escape(record.source_url),
            reviews_source_url=html.escape(record.reviews_source_url),
            product_widget=product_widget,
        )
        schema_type = "TVSeries" if record.content_type == "tv" else "Movie"
        schema: dict[str, object] = {
            "@context": "https://schema.org",
            "@type": schema_type,
            "name": record.title,
            "description": record.synopsis,
            "image": record.poster_url,
            "dateCreated": str(record.year),
            "genre": record.genre,
            "director": {"@type": "Person", "name": record.director},
            "actor": [{"@type": "Person", "name": name} for name in record.cast],
            "inLanguage": "ko-KR",
            "sameAs": record.source_url,
        }
        ending_faq = self._faq_schema([
            (f"{record.title}의 결말은 어떻게 해석할 수 있나요?", record.ending_analysis),
        ])
        self._write_html(
            filename,
            f"{record.title} 넷플릭스 줄거리·결말·관람평",
            content,
            active="영화",
            page_url=page_url,
            description=f"{record.title} 시놉시스, 등장인물, 관전 포인트, 결말 해석과 실제 관람객 호불호를 정리했습니다.",
            og_image=record.poster_url,
            og_type="video.tv_show" if record.content_type == "tv" else "video.movie",
            robots="noindex,follow" if dry_run else "index,follow,max-image-preview:large",
            structured_data=[schema, ending_faq],
            alternate_urls={"ko": page_url, "x-default": page_url},
            asset_prefix=asset_prefix,
            monetize=True,
            og_image_width=500,
            og_image_height=750,
            compact_runtime=True,
        )
        rendered = (self.public_dir / filename).read_text(encoding="utf-8")
        if 'class="toss-shopping-card product-recommendation"' not in rendered:
            raise RuntimeError(f"Toss product widget missing from {filename}")

    def _product_card_html(self, product: ProductLink, recommendation_reason: str) -> str:
        description = self._product_description(product)
        price_html = self._product_price_html(product)
        image_html = ""
        if product.image_url:
            image_html = (
                f'<a class="product-recommendation-image-link" href="{html.escape(product.url)}" '
                'rel="sponsored nofollow noopener" target="_blank" tabindex="-1" aria-hidden="true">'
                f'<img class="product-recommendation-image" src="{html.escape(product.image_url)}" '
                f'alt="{html.escape(product.name)} 상품 이미지" width="220" height="220" '
                'loading="lazy" decoding="async" referrerpolicy="no-referrer"></a>'
            )
        reviews_html = self._product_reviews_html(product)
        trust_html = self._product_trust_html(product)
        return f"""
          <aside class="toss-shopping-card product-recommendation" aria-label="토스쇼핑 추천 상품">
            {image_html}
            <div class="product-recommendation-body">
              <p class="product-recommendation-label">🔥 오늘 실시간 추천 특가</p>
              <div class="product-benefit-badges" aria-label="상품 혜택 안내">
                <span>[토스 인기 특가]</span><span>[무료배송 대상]</span>
              </div>
              <p class="product-recommendation-name">{html.escape(product.name)}</p>
              {price_html}
              {trust_html}
              <p class="product-recommendation-reason">{html.escape(recommendation_reason)}</p>
              <p class="product-recommendation-description">{html.escape(description)}</p>
              <p class="product-recommendation-guide">구성·용량과 현재 가격, 배송 조건을 상세 페이지에서 비교해 보세요.</p>
              <a class="toss-cta-button product-recommendation-link" href="{html.escape(product.url)}"
                 rel="sponsored nofollow noopener noreferrer" target="_blank">👉 [최저가 확인] 오늘 한정 특가 및 실구매자 후기 보기</a>
              {reviews_html}
              <p class="product-recommendation-disclosure">이 링크를 통해 구매하면 운영자가 일정 수수료를 받을 수 있으며, 구매 가격에는 영향을 주지 않습니다.</p>
            </div>
          </aside>
        """

    @staticmethod
    def _product_trust_html(product: ProductLink) -> str:
        if product.review_score:
            count = f" · 후기 {product.review_count:,}개" if product.review_count else ""
            label = f"★ {product.review_score:.1f}점{count}"
        else:
            label = "★ 실구매자 만족도와 최신 후기는 상품 페이지에서 확인"
        return f'<p class="product-trust-card">{html.escape(label)}</p>'

    def _write_product_catalog(self) -> None:
        catalog = {
            product.cache_key: {
                "name": product.name,
                "url": product.url,
                "keywords": list(product.keywords),
                "image_url": product.image_url,
                "display_price": product.display_price,
                "original_price": product.original_price,
                "discount_rate": product.discount_rate,
                "review_score": product.review_score,
                "review_count": product.review_count,
                "html": self._product_card_html(
                    product,
                    "이 글과 관련해 함께 비교해 볼 수 있는 상품입니다.",
                )
            }
            for product in PRODUCT_LINKS
        }
        (self.public_dir / "product-catalog.json").write_text(
            json.dumps(catalog, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    @staticmethod
    def _product_price_html(product: ProductLink) -> str:
        if not product.display_price:
            return ""
        current = f"{product.display_price:,}원"
        original = (
            f'<del>{product.original_price:,}원</del> '
            if product.original_price > product.display_price
            else ""
        )
        discount = f'<strong>{product.discount_rate}% 할인</strong> ' if product.discount_rate else ""
        return (
            '<p class="product-recommendation-price">'
            f'{discount}{original}<span>{current}</span>'
            '</p>'
        )

    @staticmethod
    def _product_reviews_html(product: ProductLink) -> str:
        data = product.review_data
        reviews = data.get("reviews") if isinstance(data, dict) else None
        try:
            rating = float(data.get("rating") or 0)
        except (AttributeError, TypeError, ValueError):
            rating = 0
        try:
            review_count = int(data.get("review_count") or 0)
        except (AttributeError, TypeError, ValueError):
            review_count = 0
        if not isinstance(reviews, list) or not reviews:
            summary = (
                f'<p class="product-user-reviews-summary">평점 {rating:.1f}점 · 후기 {review_count:,}개</p>'
                if rating and review_count
                else ""
            )
            return (
                '<div class="product-user-reviews">'
                '<p class="product-user-reviews-title">토스쇼핑 상품 평가</p>'
                f'{summary}'
                f'<p class="product-user-reviews-empty"><a href="{html.escape(product.url)}" '
                'rel="sponsored nofollow noopener" target="_blank">상품 페이지에서 최신 후기를 확인해 보세요.</a></p>'
                '</div>'
            )
        summary = f"평점 {rating:.1f}점 · 후기 {review_count:,}개" if rating and review_count else "토스쇼핑 구매 후기"
        items: list[str] = []
        for review in reviews[:3]:
            if not isinstance(review, dict):
                continue
            text = re.sub(r"\s+", " ", str(review.get("text") or "")).strip()
            if not text:
                continue
            text = text[:220].rstrip()
            author = str(review.get("author") or "구매자")
            try:
                review_rating = int(review.get("rating") or 0)
            except (TypeError, ValueError):
                review_rating = 0
            rating_label = f"★ {review_rating}" if review_rating else "구매 후기"
            items.append(
                '<li class="product-user-review">'
                f'<span class="product-user-review-rating">{rating_label}</span>'
                f'<q>{html.escape(text)}</q>'
                f'<span class="product-user-review-author">{html.escape(author)}</span>'
                '</li>'
            )
        if not items:
            return ""
        return (
            '<div class="product-user-reviews">'
            '<p class="product-user-reviews-title">실제 구매자 후기</p>'
            f'<p class="product-user-reviews-summary">{html.escape(summary)}</p>'
            f'<ul>{"".join(items)}</ul>'
            f'<a class="product-user-reviews-more" href="{html.escape(product.url)}" '
            'rel="sponsored nofollow noopener" target="_blank">토스쇼핑에서 후기 전체 보기 →</a>'
            '<p class="product-user-reviews-note">구매자 개인의 경험이며 상품 효과를 보장하지 않습니다.</p>'
            '</div>'
        )

    def _write_localized_post_pages(self, post: Post, alternates: dict[str, str]) -> None:
        aliases = self._search_aliases(post)
        alias_text = ", ".join(aliases[:16])
        display_author = self._display_author(post)
        for lang, _label in LANGUAGE_OPTIONS:
            if lang == "ko":
                continue
            copy = LOCALIZED_POST_COPY.get(lang, LOCALIZED_POST_COPY["en"])
            direction = ' dir="rtl"' if lang == "ar" else ""
            title = f'{copy["label"]}: {post.title}'
            cover_html = ""
            if post.cover_image:
                cover_html = (
                    f'<img class="cover" src="{html.escape(post.cover_image)}" '
                    f'alt="{html.escape(post.cover_image_alt)}" width="1200" height="675" '
                    'loading="eager" fetchpriority="high" decoding="async">'
                )
            content = f"""
        <article class="post localized-post"{direction}>
          <a class="back" href="../{html.escape(post.slug)}.html">{html.escape(copy["original"])}</a>
          {cover_html}
          <header>
            <p class="meta">{html.escape(copy["label"])} · {post.date:%Y-%m-%d}</p>
            <h1>{html.escape(post.title)}</h1>
            <p class="localized-notice">{html.escape(copy["notice"])}</p>
            <div class="byline">
              <span class="author-avatar" aria-hidden="true">{html.escape(self._author_avatar(display_author))}</span>
              <span>{html.escape(display_author)}</span>
            </div>
            <div class="tags">{self._tag_html(post.tags, prefix="../")}</div>
          </header>
          <section class="localized-keywords">
            <strong>{html.escape(copy["summary"])}</strong>
            <p>{html.escape(post.excerpt)}</p>
          </section>
          <section class="localized-keywords">
            <strong>{html.escape(copy["keywords"])}</strong>
            <span>{html.escape(alias_text)}</span>
          </section>
          <p><a class="read-original" href="../{html.escape(post.slug)}.html">{html.escape(copy["read"])}</a></p>
        </article>
            """
            self._write_lightweight_localized_html(
                self._localized_post_filename(post, lang),
                title,
                content,
                page_url=self._page_url(self._localized_post_filename(post, lang)),
                description=f'{copy["label"]}: {post.excerpt}',
                html_lang=lang,
                alternate_urls=alternates,
            )

    def _write_lightweight_localized_html(
        self,
        filename: str,
        title: str,
        content: str,
        page_url: str,
        description: str,
        html_lang: str,
        alternate_urls: dict[str, str],
    ) -> None:
        alternate_link_tags = "\n".join(
            f'  <link rel="alternate" hreflang="{html.escape(lang)}" href="{html.escape(url)}">'
            for lang, url in sorted(alternate_urls.items())
        )
        page = f"""<!doctype html>
<html lang="{html.escape(html_lang)}">
<head>
{GTM_HEAD_HTML}
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="preconnect" href="https://images.unsplash.com">
  <link rel="preconnect" href="https://images.pexels.com">
  <link rel="preconnect" href="https://cdn.pixabay.com">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}">
  <meta property="og:type" content="article">
  <meta property="og:site_name" content="{html.escape(self.site_title)}">
  <meta property="og:title" content="{html.escape(title)}">
  <meta property="og:description" content="{html.escape(description)}">
  <meta property="og:url" content="{html.escape(page_url)}">
  <link rel="canonical" href="{html.escape(page_url)}">
{alternate_link_tags}
  <style>
    body{{margin:0;background:#f7f5ef;color:#232323;font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;line-height:1.75}}
    main{{width:min(760px,100% - 32px);margin:0 auto;padding:28px 0 48px}}
    a{{color:#0f766e;text-decoration:none}}a:hover{{text-decoration:underline}}
    .post{{background:#fffdf8;border:1px solid #ded8ca;border-radius:10px;padding:22px}}
    .back{{display:inline-block;margin-bottom:14px;font-size:.9rem}}
    .cover{{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px;margin-bottom:16px}}
    .meta{{margin:0 0 6px;color:#6b675e;font-size:.86rem}}
    h1{{margin:0 0 10px;font-size:clamp(1.35rem,4vw,2rem);line-height:1.35}}
    .localized-notice,.localized-keywords{{color:#6b675e}}
    .localized-keywords{{margin:16px 0;padding:14px 16px;border:1px solid #ded8ca;border-radius:8px;background:#f7f5ef;font-size:.92rem}}
    .localized-keywords strong{{display:block;margin-bottom:6px;color:#0f766e}}
    .localized-keywords p{{margin:0}}
    .tags{{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}}
    .tag{{border:1px solid #ded8ca;border-radius:999px;padding:2px 8px;font-size:.8rem;color:#6b675e}}
    .read-original{{display:inline-flex;align-items:center;justify-content:center;min-height:38px;padding:0 14px;border-radius:999px;background:#0f766e;color:#fff;font-weight:700}}
    .read-original:hover{{text-decoration:none;filter:brightness(.94)}}
  </style>
</head>
<body>
{GTM_BODY_HTML}
  <main>{content}</main>
</body>
</html>
"""
        target = self.public_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")

    def _ad_slot(self) -> str:
        pub = html.escape(self.adsense_publisher_id or "ca-pub-3870943054399059")
        return f"""<div class="ad-slot" aria-label="광고 영역">
          <div class="ad-label">광고</div>
          <ins class="adsbygoogle" style="display:block" data-ad-client="{pub}"
               data-ad-format="auto" data-full-width-responsive="true"></ins>
          <script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script>
        </div>"""

    @staticmethod
    def _extract_source_links(markdown_text: str) -> list[tuple[str, str]]:
        links: list[tuple[str, str]] = []
        for label, url in re.findall(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", markdown_text):
            clean_label = re.sub(r"\s+", " ", label).strip()
            clean_url = url.strip()
            if not clean_label or any(existing_url == clean_url for _existing_label, existing_url in links):
                continue
            links.append((clean_label[:90], clean_url))
            if len(links) >= 8:
                break
        # Exclude Markdown delimiters from bare URLs.  In particular, a link
        # whose label is itself a URL (``[https://example.com](...)``) used to
        # be captured as one malformed value containing ``](https://``.
        for url in re.findall(r"(?<!\]\()https?://[^\s<>()\[\]]+", markdown_text):
            clean_url = url.rstrip(".,)]")
            if any(existing_url == clean_url for _existing_label, existing_url in links):
                continue
            label = StaticSiteBuilder._source_label_for_url(clean_url)
            if label is None:
                continue
            links.append((label, clean_url))
            if len(links) >= 8:
                break
        return links

    @staticmethod
    def _source_label_for_url(url: str) -> str | None:
        try:
            parsed = urlsplit(url)
            # Accessing hostname performs additional validation (for example,
            # malformed IPv6 brackets) which netloc alone does not guarantee.
            host = (parsed.hostname or "").lower().removeprefix("www.")
        except ValueError:
            return None
        if parsed.scheme not in {"http", "https"} or not host:
            return None
        if "korea.kr" in host:
            return "정책브리핑 원문"
        if "visitkorea.or.kr" in host:
            return "한국관광공사 VisitKorea"
        if "whitehouse.gov" in host:
            return "미국 백악관 원문"
        if "nasa.gov" in host:
            return "NASA 원문"
        if "ftc.gov" in host:
            return "FTC 원문"
        if "bls.gov" in host:
            return "BLS 원문"
        if "ed.gov" in host:
            return "미 교육부 원문"
        return host or "원문 링크"

    def _enriched_source_links(self, post: Post) -> list[tuple[str, str]]:
        links = list(post.source_links or [])

        def add(label: str, url: str) -> None:
            if len(links) >= 8:
                return
            if any(existing_url == url for _existing_label, existing_url in links):
                return
            links.append((label, url))

        urls = " ".join(url for _label, url in links).lower()
        if self._is_government_post(post):
            add("정책브리핑 보도자료 목록", "https://www.korea.kr/briefing/pressReleaseList.do")
            add("대한민국 정책브리핑", "https://www.korea.kr/")
        elif "visitkorea.or.kr" in urls or post.category == "생활":
            add("한국관광공사 VisitKorea", "https://korean.visitkorea.or.kr/")
            add("한국관광공사 기관 안내", "https://knto.or.kr/")
        elif post.category == "기술":
            add("Google Search Central", "https://developers.google.com/search")
            add("Google Trends", "https://trends.google.com/trends/")
        elif any(host in urls for host in ("whitehouse.gov", "nasa.gov", "ftc.gov", "bls.gov", "ed.gov")):
            add("USA.gov", "https://www.usa.gov/")
            add("Federal Register", "https://www.federalregister.gov/")
        else:
            add("브리핑웨이브 편집정책", f"{self.site_url}/editorial-policy.html")
            add("브리핑웨이브 소개", f"{self.site_url}/about.html")

        return links

    def _source_links_html(self, post: Post) -> str:
        links = self._enriched_source_links(post)
        if not links:
            return ""
        items = "\n".join(
            f'<a class="official-source-badge" href="{html.escape(url)}" '
            f'rel="nofollow noopener noreferrer" target="_blank"><span>공식 출처</span>{html.escape(label)} ↗</a>'
            for label, url in links
        )
        return f"""
          <section class="source-box" aria-label="참고 자료">
            <h2>공식 정보는 어디에서 확인하나요?</h2>
            <div class="official-source-actions">{items}</div>
          </section>
        """

    def _reader_faq_items(self, post: Post) -> list[tuple[str, str]]:
        primary_tag = self._primary_context_tag(post)
        if self._is_government_post(post) or post.category in {"정책", "정치"}:
            faq = [
                (f"{primary_tag} 지원·적용 대상은 어디서 확인하나요?", "본문의 소득·지역·연령·사업자 조건을 먼저 확인한 뒤, 담당 기관의 공식 공고에서 제외 대상과 중복 지원 제한을 확인하세요."),
                ("신청처와 마감일은 어떻게 확인하나요?", "아래 공식 출처 버튼에서 접수 시작·마감 시각, 온라인·방문 신청 여부와 필수 서류를 확인하세요."),
            ]
        elif post.category == "기술":
            faq = [
                (f"{primary_tag}는 누가 언제부터 이용할 수 있나요?", "지원 기기·지역·요금제·출시 시점을 제품 또는 기관의 공식 안내에서 확인하세요."),
                ("도입 전에 어떤 조건을 비교해야 하나요?", "가격뿐 아니라 개인정보 처리, 보안 업데이트, 기존 서비스와의 호환 조건을 함께 비교하세요."),
            ]
        elif post.category in {"생활", "핫이슈"}:
            faq = [
                (f"{primary_tag}를 이용하기 전에 무엇을 준비해야 하나요?", "본문에 나온 예약·신청·방문 조건과 준비물, 이용 제외 조건을 먼저 확인하세요."),
                ("가격이나 운영시간은 어디서 다시 확인하나요?", "방문 또는 구매 직전에 운영 기관의 공식 페이지에서 최신 가격, 휴무일과 이용 시간을 확인하세요."),
            ]
        elif post.category == "스포츠":
            faq = [
                (f"{primary_tag} 일정과 출전 명단은 확정됐나요?", "경기 직전 공식 대회 페이지에서 현지 시각, 최종 명단과 부상·징계 여부를 확인하세요."),
                ("전망을 볼 때 함께 확인할 변수는 무엇인가요?", "최근 기록과 함께 개최지 이동 거리, 휴식일, 대회 규정을 비교하면 판단에 도움이 됩니다."),
            ]
        else:
            faq = [
                (f"{primary_tag}의 핵심 조건은 무엇인가요?", "본문의 날짜·대상·수치와 예외 조건을 먼저 확인하고 내 상황에 적용되는지 비교하세요."),
                ("추가 변경 사항은 어디서 확인하나요?", "아래 공식 출처 버튼에서 후속 공지와 최신 운영 조건을 확인하세요."),
            ]
        return faq

    @staticmethod
    def _faq_schema(items: list[tuple[str, str]]) -> dict[str, object]:
        return {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": question,
                    "acceptedAnswer": {"@type": "Answer", "text": answer},
                }
                for question, answer in items
            ],
        }

    def _reader_context_html(
        self,
        post: Post,
        faq: list[tuple[str, str]] | None = None,
    ) -> str:
        faq = faq or self._reader_faq_items(post)
        items = "\n".join(
            f"<div><dt>{html.escape(question)}</dt><dd>{html.escape(answer)}</dd></div>"
            for question, answer in faq
        )
        return f"""
          <section class="reader-context" aria-label="자주 묻는 질문">
            <h2>자주 묻는 질문</h2>
            <dl class="reader-faq">{items}</dl>
          </section>
        """

    def _semantic_body_html(self, post: Post) -> str:
        """Annotate the first press-release summary block without changing its text."""
        if not self._is_government_post(post):
            return post.body_html
        match = re.search(r"<blockquote>.*?</blockquote>", post.body_html, flags=re.S)
        if not match:
            return post.body_html
        summary = (
            '<section id="executive-summary" role="doc-abstract" '
            'aria-labelledby="executive-summary-title">'
            '<h2 id="executive-summary-title">핵심 요약</h2>'
            f'{match.group(0)}</section>'
        )
        remainder = post.body_html[match.end():]
        facts = ""
        if "핵심 팩트" not in post.body_html and "주요 수치" not in post.body_html:
            fact_items = [
                re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", paragraph))).strip()
                for paragraph in re.findall(r"<p>(.*?)</p>", match.group(0), flags=re.S)
            ]
            fact_items = [item for item in fact_items if item][:4]
            if fact_items:
                facts = (
                    '<section class="key-facts" aria-labelledby="key-facts-title">'
                    '<h2 id="key-facts-title">핵심 팩트 (Key Facts)</h2><ul>'
                    + "".join(f"<li>{html.escape(item)}</li>" for item in fact_items)
                    + "</ul></section>"
                )
        introduction = post.body_html[:match.start()]
        return summary + facts + introduction + remainder

    def _home_notice_strip_html(self, posts: list[Post], limit: int = 4) -> str:
        notice_markers = {"나라장터", "입찰공고", "공공조달", "보도자료", "공고"}
        notices = [post for post in posts if notice_markers & set(post.tags)][:limit]
        actions = (
            '<div class="home-notice-actions">'
            '<a class="bid-plan-link" href="./bid-plan.html">입찰 준비 타임라인 →</a>'
            '<a class="bid-plan-link" href="./bid-plan-guide.html">타임라인 사용 안내 →</a>'
            '</div>'
        )
        cards = "".join(
            f'<a class="home-notice-card" href="./{html.escape(post.slug)}.html">'
            f'<span>{html.escape(post.category)} · {post.date:%m.%d}</span>'
            f'<strong>{html.escape(post.title)}</strong>'
            f'<small>{html.escape(post.excerpt[:90])}</small></a>'
            for post in notices
        )
        return (
            '<section class="home-notices" aria-labelledby="home-notices-title">'
            '<div class="home-notices-heading"><h2 id="home-notices-title">오늘의 주요 입찰·공고</h2>'
            f'{actions}</div>'
            + (f'<div class="home-notice-grid">{cards}</div>' if cards else
               '<p>새 입찰·지원 공고가 수집되면 이 자리에 요약됩니다.</p>')
            + '</section>'
        )

    def _recommended_post_pool(
        self,
        posts: list[Post],
        per_category: int = 15,
    ) -> dict[str, list[dict[str, str]]]:
        """Build a compact, deterministic pool for client-side recommendations."""
        grouped: dict[str, list[Post]] = {}
        for post in posts:
            if post.category:
                grouped.setdefault(post.category, []).append(post)

        category_order = list(dict.fromkeys([*self.categories, *grouped.keys()]))
        pool: dict[str, list[dict[str, str]]] = {}
        for category in category_order:
            candidates = grouped.get(category, [])
            if not candidates:
                continue
            ranked = sorted(
                candidates,
                key=lambda post: (post.quality_score, post.date),
                reverse=True,
            )[: max(1, per_category)]
            pool[category] = [
                {
                    "title": post.title,
                    "url": f"./{post.slug}.html",
                    "thumbnail": self._image_src_for_width(post.cover_image, 720),
                    "summary": post.excerpt[:120],
                }
                for post in ranked
            ]
        return pool

    def _recommended_posts_html(self, posts: list[Post]) -> str:
        pool = self._recommended_post_pool(posts)
        if not pool:
            return ""

        tabs: list[str] = []
        for index, category in enumerate(pool):
            selected = "true" if index == 0 else "false"
            tab_index = "0" if index == 0 else "-1"
            tabs.append(
                f'<button class="recommended-tab" id="recommended-tab-{index}" role="tab" '
                f'aria-selected="{selected}" aria-controls="recommended-panel" tabindex="{tab_index}" '
                f'data-recommended-category="{html.escape(category, quote=True)}">'
                f'{html.escape(category)}</button>'
            )

        skeletons = "".join(
            '<div class="recommended-skeleton" aria-hidden="true">'
            '<span class="recommended-skeleton-image"></span>'
            '<span class="recommended-skeleton-line short"></span>'
            '<span class="recommended-skeleton-line"></span>'
            '</div>'
            for _ in range(4)
        )
        serialized = json.dumps(pool, ensure_ascii=False, separators=(",", ":"))
        serialized = (
            serialized.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        runtime = r"""
  <script>
  window.RECOMMENDED_POSTS=__RECOMMENDED_POSTS__;
  (function(){
    function shuffle(items){
      var copy=items.slice();
      for(var i=copy.length-1;i>0;i--){
        var j=Math.floor(Math.random()*(i+1));
        var swap=copy[i];copy[i]=copy[j];copy[j]=swap;
      }
      return copy;
    }
    function esc(value){
      return String(value||'').replace(/[&<>"']/g,function(character){
        return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character];
      });
    }
    function initialize(){
      var section=document.querySelector('[data-recommended-posts]');
      var panel=document.getElementById('recommended-panel');
      var refreshButton=document.getElementById('recommended-refresh-button');
      var refreshStatus=document.getElementById('recommended-refresh-status');
      if(!section||!panel)return;
      var tabs=Array.prototype.slice.call(section.querySelectorAll('[data-recommended-category]'));
      var pool=window.RECOMMENDED_POSTS||{};
      var currentCategory='';
      function render(category,animate){
        var candidates=shuffle(pool[category]||[]);
        var count=Math.min(4,candidates.length);
        var storageKey='briefwave-recommended-'+category;
        var previous=[];
        try{previous=(sessionStorage.getItem(storageKey)||'').split('|').filter(Boolean);}catch(error){}
        var previousSet=new Set(previous);
        var fresh=candidates.filter(function(item){return !previousSet.has(item.url);});
        var repeated=candidates.filter(function(item){return previousSet.has(item.url);});
        var selected=fresh.concat(repeated).slice(0,count);
        var activeTab=tabs.find(function(tab){return tab.dataset.recommendedCategory===category;});
        panel.innerHTML=selected.map(function(item){
          var image=item.thumbnail
            ? '<span class="recommended-card-media"><img src="'+esc(item.thumbnail)+'" alt="'+esc(item.title)+' - 핵심 내용 요약 이미지" width="720" height="405" loading="lazy" decoding="async"></span>'
            : '<span class="recommended-card-media recommended-card-placeholder" aria-hidden="true">BriefWave</span>';
          return '<article class="recommended-card"><a href="'+esc(item.url)+'">'+image+
            '<span class="recommended-card-body"><span class="recommended-card-badge">'+esc(category)+'</span>'+
            '<h3>'+esc(item.title)+'</h3><span class="recommended-card-summary">'+esc(item.summary)+'</span></span></a></article>';
        }).join('');
        if(animate){
          panel.classList.remove('is-refreshing');
          void panel.offsetWidth;
          panel.classList.add('is-refreshing');
        }
        if(activeTab)panel.setAttribute('aria-labelledby',activeTab.id);
        if(refreshStatus)refreshStatus.textContent=category+' 추천 기사 '+selected.length+'개를 새로 표시했습니다.';
        try{sessionStorage.setItem(storageKey,selected.map(function(item){return item.url;}).join('|'));}catch(error){}
      }
      function activate(tab){
        tabs.forEach(function(item){
          var active=item===tab;
          item.setAttribute('aria-selected',active?'true':'false');
          item.tabIndex=active?0:-1;
        });
        currentCategory=tab.dataset.recommendedCategory;
        render(currentCategory,false);
      }
      tabs.forEach(function(tab,index){
        tab.addEventListener('click',function(){activate(tab);});
        tab.addEventListener('keydown',function(event){
          if(event.key!=='ArrowLeft'&&event.key!=='ArrowRight')return;
          event.preventDefault();
          var direction=event.key==='ArrowRight'?1:-1;
          var next=tabs[(index+direction+tabs.length)%tabs.length];
          next.focus();activate(next);
        });
      });
      if(refreshButton){
        refreshButton.addEventListener('click',function(){
          if(!currentCategory||refreshButton.disabled)return;
          refreshButton.disabled=true;
          render(currentCategory,true);
          window.setTimeout(function(){
            panel.classList.remove('is-refreshing');
            refreshButton.disabled=false;
          },320);
        });
      }
      if(tabs.length)activate(tabs[0]);
    }
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initialize,{once:true});
    else initialize();
  })();
  </script>
""".replace("__RECOMMENDED_POSTS__", serialized)

        return (
            '<section class="recommended-posts" data-recommended-posts '
            'aria-labelledby="recommended-posts-title">'
            '<div class="recommended-heading"><div class="recommended-heading-copy">'
            '<p class="recommended-kicker">EDITOR’S PICK</p>'
            '<h2 id="recommended-posts-title">✨ 브리핑웨이브 에디터 추천</h2></div>'
            '<button class="recommended-refresh-button" id="recommended-refresh-button" type="button" '
            'aria-label="현재 카테고리의 새로운 추천 기사 보기">새로운 추천 보기 <span aria-hidden="true">🔄</span></button></div>'
            '<div class="recommended-tabs" role="tablist" aria-label="추천 기사 카테고리">'
            f'{"".join(tabs)}</div>'
            '<div class="recommended-grid" id="recommended-panel" role="tabpanel" aria-live="polite">'
            f'{skeletons}</div><span class="visually-hidden" id="recommended-refresh-status" '
            'aria-live="polite"></span></section>' + runtime
        )

    def _not_found_post_pool(self, posts: list[Post], limit: int = 48) -> list[dict[str, str]]:
        """Return a category-balanced, root-relative recommendation pool for 404 pages."""
        grouped = self._recommended_post_pool(posts, per_category=8)
        if not grouped:
            return []

        categories = list(grouped)
        max_category_size = max(len(items) for items in grouped.values())
        recommendations: list[dict[str, str]] = []
        for item_index in range(max_category_size):
            for category in categories:
                items = grouped[category]
                if item_index >= len(items):
                    continue
                item = items[item_index]
                recommendations.append(
                    {
                        "title": item["title"],
                        "url": "/" + item["url"].removeprefix("./"),
                        "category": category,
                        "thumb": item["thumbnail"],
                    }
                )
                if len(recommendations) >= limit:
                    return recommendations
        return recommendations

    def _write_404(self, posts: list[Post]) -> None:
        recommendations = self._not_found_post_pool(posts)
        serialized = json.dumps(recommendations, ensure_ascii=False, separators=(",", ":"))
        serialized = (
            serialized.replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
        skeletons = "".join(
            '<article class="error-post-card error-post-skeleton" aria-hidden="true">'
            '<span class="error-post-thumb"></span><span class="error-post-info">'
            '<span class="error-skeleton-line short"></span>'
            '<span class="error-skeleton-line"></span></span></article>'
            for _ in range(3)
        )
        content = f"""
        <section class="error-container" aria-labelledby="error-title">
          <p class="error-code" aria-hidden="true">404</p>
          <h1 class="error-title" id="error-title">앗, 페이지를 찾을 수 없습니다 😅</h1>
          <p class="error-desc">
            요청하신 주소가 변경되었거나 삭제되었습니다.<br>
            대신, <strong>브리핑웨이브 에디터가 추천하는 흥미로운 글</strong>을 둘러보세요.
          </p>
          <section class="error-recommendations" aria-labelledby="error-recommendations-title">
            <h2 id="error-recommendations-title">이런 글은 어떠신가요?</h2>
            <div id="random-posts-container" class="random-posts-grid" aria-live="polite">
              {skeletons}
            </div>
          </section>
          <a href="/" class="home-btn">메인 홈으로 가기</a>
        </section>
        <script>
        window.AVAILABLE_POSTS={serialized};
        (function(){{
          function shuffle(items){{
            var copy=items.slice();
            for(var i=copy.length-1;i>0;i--){{
              var j=Math.floor(Math.random()*(i+1));
              var swap=copy[i];copy[i]=copy[j];copy[j]=swap;
            }}
            return copy;
          }}
          function esc(value){{
            return String(value||'').replace(/[&<>"']/g,function(character){{
              return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[character];
            }});
          }}
          function render(){{
            var container=document.getElementById('random-posts-container');
            var posts=Array.isArray(window.AVAILABLE_POSTS)?window.AVAILABLE_POSTS:[];
            if(!container)return;
            if(!posts.length){{
              container.innerHTML='<p class="error-posts-empty">추천 기사를 준비하고 있습니다.</p>';
              return;
            }}
            var selected=shuffle(posts).slice(0,Math.min(3,posts.length));
            var previous=[];
            try{{previous=(sessionStorage.getItem('briefwave-404-posts')||'').split('|').filter(Boolean);}}catch(error){{}}
            if(posts.length>selected.length&&selected.every(function(post){{return previous.indexOf(post.url)!==-1;}})){{
              var replacement=posts.find(function(post){{return previous.indexOf(post.url)===-1;}});
              if(replacement)selected[selected.length-1]=replacement;
            }}
            container.innerHTML=selected.map(function(post){{
              var media=post.thumb
                ? '<img src="'+esc(post.thumb)+'" alt="'+esc(post.title)+' - 핵심 내용 요약 이미지" class="error-post-thumb" width="720" height="405" loading="lazy" decoding="async">'
                : '<span class="error-post-thumb error-post-placeholder" aria-hidden="true">BriefWave</span>';
              return '<article class="error-post-card"><a href="'+esc(post.url)+'">'+media+
                '<span class="error-post-info"><span class="error-post-category">'+esc(post.category)+'</span>'+
                '<h3 class="error-post-title">'+esc(post.title)+'</h3></span></a></article>';
            }}).join('');
            try{{sessionStorage.setItem('briefwave-404-posts',selected.map(function(post){{return post.url;}}).join('|'));}}catch(error){{}}
          }}
          if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',render,{{once:true}});
          else render();
        }})();
        </script>
        """
        self._write_html(
            "404.html",
            "페이지를 찾을 수 없습니다",
            content,
            page_url=self._page_url("404.html"),
            description="요청하신 페이지를 찾을 수 없습니다. 브리핑웨이브 추천 기사를 확인해 보세요.",
            robots="noindex,follow",
            asset_prefix="/",
            monetize=False,
        )

    @staticmethod
    def _primary_context_tag(post: Post) -> str:
        skip = {"보도자료", "보도기사", post.category, "정부", "공공기관"}
        for tag in post.tags:
            clean = str(tag).strip()
            if clean and clean not in skip:
                return clean
        return post.category or "이 주제"

    def _editorial_note_html(self, post: Post) -> str:
        if self._is_government_post(post):
            note = "공식 발표를 그대로 옮기기보다 독자가 확인해야 할 대상, 시점, 절차, 후속 확인 경로를 중심으로 다시 정리했습니다."
        elif post.category == "기술":
            note = "제품·서비스 발표는 기능 설명과 실제 사용자 영향을 나누고, 출처에 없는 성능·가격·출시일은 임의로 보태지 않습니다."
        elif post.category in {"핫이슈", "생활"}:
            note = "방문·신청·구매 판단에 필요한 조건을 중심으로 정리하며, 직접 경험하지 않은 내용을 후기처럼 쓰지 않습니다."
        else:
            note = "확인 가능한 공개 자료와 원문 기준으로 사실과 해석을 구분해 편집합니다."
        return f"""
          <section class="editorial-note" aria-label="편집 기준">
            <h2>편집 기준</h2>
            <p>{html.escape(note)}</p>
          </section>
        """

    def _related_posts_html(self, post: Post, posts: list[Post]) -> str:
        candidates: list[tuple[int, Post]] = []
        post_tags = set(post.tags)
        for other in posts:
            if other.slug == post.slug:
                continue
            score = 0
            if other.category == post.category:
                score += 3
            score += len(post_tags.intersection(other.tags)) * 2
            if score:
                candidates.append((score, other))
        related = [item for _score, item in sorted(candidates, key=lambda pair: (pair[0], pair[1].date), reverse=True)[:4]]
        if not related:
            related = [item for item in posts if item.slug != post.slug][:4]
        if not related:
            return ""
        cards = "\n".join(
            f"""
              <li>
                <a href="./{html.escape(item.slug)}.html">{html.escape(item.title)}</a>
                <span>{html.escape(item.category)} · {item.date:%Y-%m-%d}</span>
              </li>
            """
            for item in related
        )
        return f"""
          <section class="related-posts" aria-label="관련 글">
            <h2>함께 보면 좋은 글</h2>
            <ul>{cards}</ul>
          </section>
        """

    def _card_html(self, post: Post, priority: bool = False) -> str:
        loading = "eager" if priority else "lazy"
        fetchpriority = ' fetchpriority="high"' if priority else ""
        thumb_src = self._image_src_for_width(post.cover_image, 720)
        thumb = (
            f'<a class="card-thumb" href="./{post.slug}.html">'
            f'<img class="card-img" src="{html.escape(thumb_src)}" '
            f'alt="{html.escape(post.cover_image_alt)}" width="720" height="405" '
            f'loading="{loading}"{fetchpriority} decoding="async"></a>'
            if post.cover_image else ""
        )
        display_author = self._display_author(post)
        return f"""<article class="card">
          {thumb}
          <div class="card-body">
            <p class="meta"><span class="cat-badge">{html.escape(post.category)}</span> {post.date:%Y.%m.%d}</p>
            <h2><a href="./{post.slug}.html">{html.escape(post.title)}</a></h2>
            <p class="card-author">{html.escape(display_author)}</p>
            <p class="card-excerpt">{html.escape(post.excerpt)}</p>
            <div class="tags">{self._tag_html(post.tags[:4])}</div>
          </div>
        </article>"""

    def _home_product_strip_html(self, limit: int = 4) -> str:
        if not PRODUCT_LINKS:
            raise RuntimeError("토스쇼핑 상품 풀이 비어 있어 메인 상품 영역을 만들 수 없습니다.")
        cards: list[str] = []
        display_count = max(1, limit)
        for index, product in enumerate(PRODUCT_LINKS):
            image_html = ""
            if product.image_url:
                image_html = (
                    f'<img class="home-product-image" src="{html.escape(product.image_url)}" '
                    f'alt="{html.escape(product.name)} 상품 이미지" width="320" height="220" loading="lazy" decoding="async" '
                    'referrerpolicy="no-referrer">'
                )
            else:
                image_html = '<span class="home-product-image-placeholder" aria-hidden="true">🛍️</span>'
            price_html = ""
            if product.display_price:
                discount = (
                    f'<strong>{product.discount_rate}%</strong> '
                    if product.discount_rate
                    else ""
                )
                price_html = (
                    '<span class="home-product-price">'
                    f'{discount}{product.display_price:,}원'
                    '</span>'
                )
            rating_html = ""
            if product.review_score and product.review_count:
                rating_html = (
                    '<span class="home-product-rating">'
                    f'★ {product.review_score:.1f} · 후기 {product.review_count:,}'
                    '</span>'
                )
            cards.append(
                f'<a class="home-product-card" data-product-key="{html.escape(product.cache_key, quote=True)}" '
                f'href="{html.escape(product.url)}" '
                f'{"hidden " if index >= display_count else ""}'
                'rel="sponsored nofollow noopener noreferrer" target="_blank">'
                f'{image_html}<span class="home-product-info">'
                '<span class="home-product-badge">토스쇼핑 추천 특가</span>'
                f'<span class="home-product-name">{html.escape(product.name)}</span>'
                f'<span class="home-product-meta">{price_html}{rating_html}</span>'
                '<span class="home-product-cta">최저가·실시간 혜택 보기 →</span>'
                '</span></a>'
            )
        return (
            '<section class="home-products toss-shopping-home" aria-labelledby="home-products-title">'
            '<div class="home-products-heading">'
            '<h2 id="home-products-title">🔥 실시간 특가 TOP 4</h2>'
            '<span>토스쇼핑</span>'
            '</div>'
            '<p class="home-products-intro"><strong>💡 생활비 절약 팁</strong> '
            '토스쇼핑 인기 상품의 현재 가격과 배송 혜택을 확인해 보세요.</p>'
            f'<div class="home-product-strip" data-home-products data-display-count="{display_count}">'
            f'{"".join(cards)}</div>'
            '<p class="home-products-disclosure">상품 링크를 통해 구매하면 운영자가 일정 수수료를 받을 수 있으며, 구매 가격에는 영향을 주지 않습니다.</p>'
            '</section>'
        )

    def _bottom_recommend_widget_html(self, limit: int = 4) -> str:
        if not PRODUCT_LINKS:
            raise RuntimeError("토스쇼핑 상품 풀이 비어 있어 하단 추천 영역을 만들 수 없습니다.")
        display_count = max(1, min(limit, len(PRODUCT_LINKS)))
        cards: list[str] = []
        for index, product in enumerate(PRODUCT_LINKS):
            if product.image_url:
                image_html = (
                    '<span class="bottom-recommend-media">'
                    f'<img class="bottom-recommend-image" src="{html.escape(product.image_url)}" '
                    f'alt="{html.escape(product.name)} 상품 이미지" width="420" height="280" loading="lazy" decoding="async" '
                    'referrerpolicy="no-referrer">'
                    '<span class="bottom-recommend-shipping">무료배송</span>'
                    '</span>'
                )
            else:
                image_html = (
                    '<span class="bottom-recommend-media">'
                    '<span class="bottom-recommend-image-placeholder" aria-hidden="true">🛍️</span>'
                    '<span class="bottom-recommend-shipping">무료배송</span>'
                    '</span>'
                )
            price_html = ""
            if product.display_price:
                discount = f'<strong>{product.discount_rate}%</strong> ' if product.discount_rate else ""
                price_html = (
                    '<span class="bottom-recommend-price">'
                    f'{discount}{product.display_price:,}원'
                    '</span>'
                )
            rating_html = ""
            if product.review_score and product.review_count:
                rating_html = (
                    '<span class="bottom-recommend-rating">'
                    f'★ {product.review_score:.1f} · 후기 {product.review_count:,}'
                    '</span>'
                )
            cards.append(
                f'<a class="bottom-recommend-card" data-bottom-product-key="{html.escape(product.cache_key, quote=True)}" '
                f'href="{html.escape(product.url)}" '
                f'{"hidden " if index >= display_count else ""}'
                'rel="sponsored nofollow noopener noreferrer" target="_blank">'
                f'{image_html}<span class="bottom-recommend-body">'
                '<span class="bottom-recommend-badge">주간 베스트</span>'
                f'<span class="bottom-recommend-name">{html.escape(product.name)}</span>'
                f'<span class="bottom-recommend-meta">{price_html}{rating_html}</span>'
                '<span class="bottom-recommend-cta">[최저가 확인] 혜택 및 후기 보기 →</span>'
                '</span></a>'
            )
        return (
            '<section class="bottom-recommend-widget" aria-labelledby="bottom-recommend-title">'
            '<div class="bottom-recommend-heading">'
            '<p class="bottom-recommend-kicker">WEEKLY BEST</p>'
            '<h2 id="bottom-recommend-title">💡 [브리핑웨이브 실속 추천] 놓치기 아쉬운 주간 베스트 핫딜</h2>'
            '<p>끝까지 읽어주신 독자님을 위해, 이번 주 가장 만족도가 높았던 생활비 절약 아이템을 준비했습니다.</p>'
            '</div>'
            f'<div class="bottom-recommend-grid" data-bottom-products data-display-count="{display_count}">'
            f'{"".join(cards)}</div>'
            '<p class="bottom-recommend-disclosure">상품 링크를 통해 구매하면 운영자가 일정 수수료를 받을 수 있으며, 구매 가격에는 영향을 주지 않습니다.</p>'
            '</section>'
        )

    def _common_product_widgets_html(self) -> tuple[str, str]:
        """공통 레이아웃에서 사용하는 상단·하단 토스 상품 위젯."""
        return self._home_product_strip_html(), self._bottom_recommend_widget_html()

    @staticmethod
    def _toss_product_runtime_script() -> str:
        """정적·비동기 DOM 모두에서 상품 위젯을 초기화하는 공통 런타임."""
        return """
  <script>
  (function(){
    function shuffle(cards){
      for(var i=cards.length-1;i>0;i--){
        var j=Math.floor(Math.random()*(i+1));
        var swap=cards[i];cards[i]=cards[j];cards[j]=swap;
      }
      return cards;
    }
    window.renderTossProducts=function(root){
      root=root||document;
      var strips=root.querySelectorAll('[data-home-products]');
      strips.forEach(function(strip){
        if(strip.dataset.tossProductsReady==='1')return;
        var cards=Array.prototype.slice.call(strip.querySelectorAll('.home-product-card'));
        var count=Math.min(parseInt(strip.getAttribute('data-display-count'),10)||4,cards.length);
        shuffle(cards);
        var previous=[];
        try{previous=(sessionStorage.getItem('briefwave-home-products')||'').split('|').filter(Boolean);}catch(error){}
        var previousSet=new Set(previous);
        var selected=cards.slice(0,count);
        if(cards.length>count&&previousSet.size&&selected.every(function(card){return previousSet.has(card.dataset.productKey);})){
          var replacement=cards.find(function(card){return !previousSet.has(card.dataset.productKey);});
          if(replacement)selected[count-1]=replacement;
        }
        var selectedSet=new Set(selected);
        selected.concat(cards.filter(function(card){return !selectedSet.has(card);})).forEach(function(card,index){
          card.hidden=index>=count;strip.appendChild(card);
        });
        strip.dataset.tossProductsReady='1';
        try{sessionStorage.setItem('briefwave-home-products',selected.map(function(card){return card.dataset.productKey;}).join('|'));}catch(error){}
      });

      var topKeys=new Set(Array.prototype.slice.call(document.querySelectorAll('[data-home-products] .home-product-card:not([hidden])'))
        .map(function(card){return card.dataset.productKey;}));
      var grids=root.querySelectorAll('[data-bottom-products]');
      grids.forEach(function(grid){
        if(grid.dataset.tossProductsReady==='1')return;
        var cards=Array.prototype.slice.call(grid.querySelectorAll('.bottom-recommend-card'));
        var count=Math.min(parseInt(grid.getAttribute('data-display-count'),10)||4,cards.length);
        cards.forEach(function(card){card.hidden=true;});
        var candidates=shuffle(cards.filter(function(card){return !topKeys.has(card.dataset.bottomProductKey);}));
        var previous=[];
        try{previous=(sessionStorage.getItem('briefwave-bottom-products')||'').split('|').filter(Boolean);}catch(error){}
        var previousSet=new Set(previous);
        var fresh=candidates.filter(function(card){return !previousSet.has(card.dataset.bottomProductKey);});
        var selected=fresh.slice(0,count);
        if(selected.length<count){
          selected=selected.concat(candidates.filter(function(card){return selected.indexOf(card)<0;}).slice(0,count-selected.length));
        }
        selected.forEach(function(card){card.hidden=false;grid.appendChild(card);});
        grid.dataset.tossProductsReady='1';
        try{sessionStorage.setItem('briefwave-bottom-products',selected.map(function(card){return card.dataset.bottomProductKey;}).join('|'));}catch(error){}
      });
    };
    window.renderTossProducts(document);
    if(!window.__briefwaveTossEventsBound){
      window.__briefwaveTossEventsBound=true;
      window.addEventListener('popstate',function(){window.renderTossProducts(document);});
      document.addEventListener('briefwave:content-updated',function(event){window.renderTossProducts(event.target||document);});
    }
  })();
  </script>
        """

    def _write_index(self, posts: list[Post]) -> None:
        per_page = 9
        total = len(posts)
        notice_strip = self._home_notice_strip_html(posts)
        recommended_posts = self._recommended_posts_html(posts)
        product_strip, bottom_recommend = self._common_product_widgets_html()
        if total == 0:
            content = f"""
            <section class="hero">
              <p class="hero-tagline">직접 판단에 도움이 되는 선별 브리핑을 모았습니다</p>
            </section>
            {notice_strip}
            {recommended_posts}
            {product_strip}
            <p class="empty">아직 발행된 글이 없습니다.</p>
            {bottom_recommend}
            """
            self._write_html(
                "index.html",
                self.site_title,
                content,
                active="홈",
                page_url=self._page_url("index.html"),
                description=self.site_description,
            )
            return

        total_pages = (total + per_page - 1) // per_page

        for page in range(1, total_pages + 1):
            start = (page - 1) * per_page
            end = start + per_page
            page_posts = posts[start:end]
            cards = "\n".join(self._card_html(p, priority=(page == 1 and i == 0)) for i, p in enumerate(page_posts))

            nav_html = self._pagination_html(page, total_pages)

            hero_stats = f'<p class="hero-stats">선별 글 {total}개 · {datetime.now():%Y.%m.%d} 업데이트</p>' if page == 1 else ""
            content = f"""
            <section class="hero">
              <p class="hero-tagline">직접 판단에 도움이 되는 선별 브리핑을 모았습니다</p>
              {hero_stats}
            </section>
            {notice_strip if page == 1 else ""}
            {recommended_posts if page == 1 else ""}
            {product_strip}
            <section class="grid">{cards}</section>
            {nav_html}
            {bottom_recommend}
            """

            filename = "index.html" if page == 1 else f"page{page}.html"
            self._write_html(
                filename,
                self.site_title,
                content,
                active="홈",
                page_url=self._page_url(filename),
                description=self.site_description,
                robots="index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1"
                if page == 1 else "noindex,follow",
            )

    def _write_dashboard(self, posts: list[Post]) -> None:
        category_counts: dict[str, int] = {}
        for post in posts:
            category_counts[post.category] = category_counts.get(post.category, 0) + 1
        category_rows = "\n".join(
            f"<tr><td>{html.escape(category)}</td><td>{count}</td></tr>"
            for category, count in sorted(category_counts.items())
        )
        recent_rows = "\n".join(
            f"""
            <tr>
              <td><a href="./{post.slug}.html">{html.escape(post.title)}</a></td>
              <td>{html.escape(post.category)}</td>
              <td>{post.date:%Y-%m-%d}</td>
            </tr>
            """
            for post in posts[:20]
        )
        content = f"""
        <article class="post">
          <a class="back" href="./">블로그 홈</a>
          <header>
            <p class="meta">브리핑웨이브 운영 현황</p>
            <h1>채널 대시보드</h1>
          </header>
          <section class="stats">
            <div><strong>{len(posts)}</strong><span>발행 글</span></div>
            <div><strong>{len(category_counts)}</strong><span>카테고리</span></div>
          </section>
          <h2>카테고리</h2>
          <table>
            <thead><tr><th>카테고리</th><th>글 수</th></tr></thead>
            <tbody>{category_rows or '<tr><td colspan="2">아직 글이 없습니다.</td></tr>'}</tbody>
          </table>
          <h2>최근 글</h2>
          <table>
            <thead><tr><th>제목</th><th>카테고리</th><th>날짜</th></tr></thead>
            <tbody>{recent_rows or '<tr><td colspan="3">아직 글이 없습니다.</td></tr>'}</tbody>
          </table>
        </article>
        """
        self._write_html("dashboard.html", f"{self.site_title} 운영 현황", content, active="대시보드", page_url=self._page_url("dashboard.html"))

    def _write_feed(self, posts: list[Post]) -> None:
        feed_xml = self._feed_xml(posts, "feed.xml")
        rss_xml = self._feed_xml(posts, "rss.xml")
        (self.public_dir / "feed.xml").write_text(feed_xml, encoding="utf-8")
        # Compatibility alias for services that look for /rss.xml instead of /feed.xml.
        (self.public_dir / "rss.xml").write_text(rss_xml, encoding="utf-8")

    def _feed_xml(self, posts: list[Post], filename: str) -> str:
        latest_posts = posts[:50]
        last_build = latest_posts[0].date if latest_posts else datetime.now()
        items = "\n".join(self._feed_item(post) for post in latest_posts)
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:atom="http://www.w3.org/2005/Atom"
     xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:dc="http://purl.org/dc/elements/1.1/"
     xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>{html.escape(self.site_title)}</title>
    <description>{html.escape(self.site_description)}</description>
    <link>{html.escape(self.site_url + "/")}</link>
    <atom:link href="{html.escape(self._page_url(filename))}" rel="self" type="application/rss+xml" />
    <language>ko-KR</language>
    <lastBuildDate>{self._rss_date(last_build)}</lastBuildDate>
    <pubDate>{self._rss_date(last_build)}</pubDate>
    <ttl>30</ttl>
    <generator>BriefWave StaticSiteBuilder</generator>
    <image>
      <url>{html.escape(self.site_url + "/favicon-512x512.png")}</url>
      <title>{html.escape(self.site_title)}</title>
      <link>{html.escape(self.site_url + "/")}</link>
      <width>144</width>
      <height>144</height>
    </image>
{items}
  </channel>
</rss>
"""

    def _feed_item(self, post: Post) -> str:
        post_url = self._page_url(f"{post.slug}.html")
        cover_html = ""
        if post.cover_image:
            cover_html = (
                f'<p><img src="{html.escape(self._absolute_url(post.cover_image))}" '
                f'alt="{html.escape(post.cover_image_alt or post.title)}" width="1200" height="675" '
                'loading="lazy" decoding="async"></p>'
            )
        content_html = f"{cover_html}{post.body_html}"
        categories = []
        for value in [post.category, *post.tags]:
            if value and value not in categories:
                categories.append(value)
        category_xml = "\n".join(
            f"              <category>{html.escape(value)}</category>" for value in categories[:16]
        )
        return f"""
            <item>
              <title>{html.escape(post.title)}</title>
              <link>{html.escape(post_url)}</link>
              <guid isPermaLink="true">{html.escape(post_url)}</guid>
              <description>{html.escape(post.excerpt)}</description>
              <pubDate>{self._rss_date(post.date)}</pubDate>
              <dc:creator>{html.escape(self._display_author(post))}</dc:creator>
{category_xml}
              {self._feed_image_tags(post)}
              <content:encoded>{self._cdata(content_html)}</content:encoded>
            </item>
"""

    def _feed_image_tags(self, post: Post) -> str:
        if not post.cover_image:
            return ""
        image_url = self._absolute_url(post.cover_image)
        escaped_url = html.escape(image_url)
        escaped_alt = html.escape(post.cover_image_alt or post.title)
        return (
            f'<media:thumbnail url="{escaped_url}" />\n'
            f'              <media:content url="{escaped_url}" medium="image">\n'
            f'                <media:title>{escaped_alt}</media:title>\n'
            f'              </media:content>'
        )

    @staticmethod
    def _rss_date(value: datetime) -> str:
        kst = timezone(timedelta(hours=9))
        if value.tzinfo is None:
            value = value.replace(tzinfo=kst)
        return format_datetime(value.astimezone(kst))

    @staticmethod
    def _cdata(value: str) -> str:
        return "<![CDATA[" + value.replace("]]>", "]]]]><![CDATA[>") + "]]>"

    def _write_search_index(self, posts: list[Post]) -> None:
        # create a lightweight JSON index for client-side search
        items = []
        for post in posts:
            items.append(
                {
                    "title": post.title,
                    "slug": post.slug,
                    "url": f"./{post.slug}.html",
                    "excerpt": post.excerpt,
                    "date": post.date.strftime("%Y-%m-%d"),
                    "category": post.category,
                    "tags": post.tags,
                    "author": post.author,
                    "display_author": self._display_author(post),
                    "aliases": self._search_aliases(post),
                }
            )
        (self.public_dir / "search.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def _search_aliases(post: Post) -> list[str]:
        values = [post.title, post.category, post.author, *post.tags]
        aliases: list[str] = []
        if any(tag in post.tags for tag in ("보도기사", "보도자료")) or post.slug.startswith(("krgov-", "mois-", "msit-", "mofe-", "mcst-", "khs-", "kh-")):
            aliases.extend(
                (
                    "korean government press release",
                    "south korea public agency news",
                    "official korean ministry announcement",
                    "government briefing",
                    "public institution news",
                    "韩国政府新闻稿",
                    "韓国政府プレスリリース",
                    "comunicado del gobierno coreano",
                )
            )
        for value in values:
            value_text = str(value)
            for marker, terms in SEARCH_ALIASES.items():
                if marker.lower() in value_text.lower():
                    aliases.extend(terms)
        return sorted(set(alias for alias in aliases if alias))

    def _write_search_page(self, posts: list[Post]) -> None:
        categories = sorted({post.category for post in posts})
        categories_json = json.dumps(categories, ensure_ascii=False)
        content = (
            '''
        <article class="post search-page">
          <header class="search-hero">
            <p class="meta" id="search-kicker">검색</p>
            <h1 id="search-title">기사·상품 검색</h1>
            <p class="search-help" id="search-help">키워드, 카테고리, 태그로 기사와 상품을 함께 찾을 수 있습니다.</p>
          </header>
          <section id="tag-overview" class="tag-overview" hidden></section>
          <section class="search-panel">
            <label for="q" class="visually-hidden">검색어 입력</label>
            <input id="q" type="search" placeholder="검색어를 입력하세요" autocomplete="off">
            <div id="suggestions" class="suggestions" aria-live="polite"></div>
            <div class="search-meta">
              <div class="category-filters" aria-label="카테고리 필터">
                <button type="button" class="chip active" data-category="">전체</button>
              </div>
              <label class="sort-label">정렬:
                <select id="sort">
                  <option value="recent">최신순</option>
                  <option value="oldest">오래된순</option>
                </select>
              </label>
            </div>
          </section>
          <div id="results-summary" class="results-summary" aria-live="polite"></div>
          <section id="product-results-section" class="product-search-section" hidden>
            <div class="product-search-heading">
              <h2>관련 상품</h2>
              <span id="product-results-count"></span>
            </div>
            <div id="product-results" class="product-search-results"></div>
            <p class="product-search-disclosure">상품 링크를 통해 구매하면 운영자가 일정 수수료를 받을 수 있으며, 구매 가격에는 영향을 주지 않습니다.</p>
          </section>
          <h2 id="article-results-heading" class="article-results-heading">기사</h2>
          <section id="results" class="search-results"></section>
          <nav id="search-pagination" class="pagination search-pagination" aria-label="검색 결과 페이지"></nav>
        </article>
        <script>
        const categories = '''
            + categories_json
            + ''';
        const searchIndex = [];
        const productIndex = [];
        let activeTag = '';
        let currentPage = 1;
        const resultsPerPage = 9;

        async function loadIndexes(){
          const [articleResponse, productResponse] = await Promise.all([
            fetch('./search.json'),
            fetch('./product-catalog.json')
          ]);
          const articles = await articleResponse.json();
          const productCatalog = await productResponse.json();
          return {articles, products: Object.values(productCatalog)};
        }

        function normalize(value){
          return value.normalize('NFKC').toLowerCase();
        }

        function escapeHtml(value){
          return String(value).replace(/[&<>"']/g, char => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
          }[char]));
        }

        function buildSuggestionText(query, items){
          if(!query && !activeTag) return '검색어를 입력하면 추천 검색어가 나타납니다.';
          const candidate = items.find(item => normalize(searchText(item)).includes(query));
          if(candidate) return `이런 검색어도 시도해보세요: ${candidate.title}`;
          return '검색 결과가 없으면 다른 키워드로 다시 시도해보세요.';
        }

        function renderTagOverview(tag){
          const overview = document.getElementById('tag-overview');
          const title = document.getElementById('search-title');
          const kicker = document.getElementById('search-kicker');
          const help = document.getElementById('search-help');
          if(!tag){
            overview.hidden = true;
            overview.innerHTML = '';
            title.textContent = '기사·상품 검색';
            kicker.textContent = '검색';
            help.textContent = '키워드, 카테고리, 태그로 기사와 상품을 함께 찾을 수 있습니다.';
            return;
          }

          const taggedItems = searchIndex.filter(item => (item.tags || []).includes(tag));
          const categoryCounts = taggedItems.reduce((acc, item) => {
            acc[item.category] = (acc[item.category] || 0) + 1;
            return acc;
          }, {});
          const relatedCounts = taggedItems.flatMap(item => item.tags || [])
            .filter(itemTag => itemTag !== tag)
            .reduce((acc, itemTag) => {
              acc[itemTag] = (acc[itemTag] || 0) + 1;
              return acc;
            }, {});
          const categoryText = Object.entries(categoryCounts)
            .sort((a, b) => b[1] - a[1])
            .map(([name, count]) => `<span>${escapeHtml(name)} ${count}</span>`)
            .join('');
          const relatedTags = Object.entries(relatedCounts)
            .sort((a, b) => b[1] - a[1])
            .slice(0, 8)
            .map(([name, count]) => `<a class="tag related-tag" href="./search.html?tag=${encodeURIComponent(name)}">${escapeHtml(name)}<small>${count}</small></a>`)
            .join('');

          title.textContent = `#${tag}`;
          kicker.textContent = '태그 브리핑';
          help.textContent = '같은 태그로 묶인 글을 최신순으로 모았습니다.';
          overview.hidden = false;
          overview.innerHTML = `
            <div class="tag-overview-main">
              <span class="tag-count">${taggedItems.length}</span>
              <span>개의 관련 기사</span>
            </div>
            <div class="tag-overview-meta">${categoryText || '<span>분류 없음</span>'}</div>
            <div class="related-tags" aria-label="관련 태그">${relatedTags || '<span class="muted-text">함께 쓰인 태그가 아직 없습니다.</span>'}</div>
          `;
        }

        function filterResults(query, category, sortKey){
          const normalizedQuery = normalize(query);
          const matches = searchIndex.filter(item => {
            const categoryMatch = !category || item.category === category;
            const tagMatch = !activeTag || (item.tags||[]).includes(activeTag);
            if(!categoryMatch || !tagMatch) return false;
            if(!normalizedQuery) return true;
            const haystack = normalize(searchText(item));
            return haystack.includes(normalizedQuery) || item.title.split(' ').some(w=>normalize(w).startsWith(normalizedQuery));
          });
          return matches.sort((a,b)=>{
            if(sortKey === 'oldest') return new Date(a.date) - new Date(b.date);
            return new Date(b.date) - new Date(a.date);
          });
        }

        function filterProducts(query){
          const normalizedQuery = normalize(query);
          if(!normalizedQuery || activeTag) return [];
          return productIndex.filter(product => normalize(productSearchText(product)).includes(normalizedQuery));
        }

        function productPrice(product){
          if(!product.display_price) return '';
          const discount = product.discount_rate ? `<strong>${product.discount_rate}% 할인</strong>` : '';
          const original = product.original_price > product.display_price ? `<del>${Number(product.original_price).toLocaleString('ko-KR')}원</del>` : '';
          return `<span class="product-search-price">${discount}${original}<b>${Number(product.display_price).toLocaleString('ko-KR')}원</b></span>`;
        }

        function renderProducts(products){
          const section = document.getElementById('product-results-section');
          const container = document.getElementById('product-results');
          document.getElementById('product-results-count').textContent = products.length ? `${products.length}개` : '';
          section.hidden = products.length === 0;
          if(!products.length){
            container.innerHTML = '';
            return;
          }
          container.innerHTML = products.map(product => `
            <a class="product-search-card" href="${escapeHtml(product.url)}" rel="sponsored nofollow noopener" target="_blank">
              ${product.image_url ? `<img src="${escapeHtml(product.image_url)}" alt="${escapeHtml(product.name)} 상품 이미지" width="96" height="96" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ''}
              <span class="product-search-body">
                <span class="product-search-type">상품</span>
                <strong>${escapeHtml(product.name)}</strong>
                ${productPrice(product)}
                ${product.review_score ? `<span class="product-search-review">평점 ${escapeHtml(product.review_score)}점${product.review_count ? ` · 후기 ${Number(product.review_count).toLocaleString('ko-KR')}개` : ''}</span>` : ''}
              </span>
            </a>
          `).join('');
        }

        function renderResults(results, page){
          const resultsEl = document.getElementById('results');
          if(results.length === 0){
            resultsEl.innerHTML = '<div class="no-results"><p>일치하는 기사가 없습니다.</p><p class="suggestion-text">다른 검색어를 시도하거나 카테고리를 선택해 보세요.</p></div>';
            renderPagination(0, 1);
            return;
	          }
          const totalPages = Math.max(1, Math.ceil(results.length / resultsPerPage));
          const safePage = Math.min(Math.max(1, page), totalPages);
          currentPage = safePage;
          const start = (safePage - 1) * resultsPerPage;
          const pageItems = results.slice(start, start + resultsPerPage);
	          resultsEl.innerHTML = pageItems.map(item => `
	            <article class="card search-result">
	              <div class="result-topline">
	                <span class="cat-badge">${escapeHtml(item.category)}</span>
	                <time datetime="${escapeHtml(item.date)}">${escapeHtml(item.date)}</time>
	              </div>
	              <h2><a href="${escapeHtml(item.url || `./${encodeURIComponent(item.slug)}.html`)}">${escapeHtml(item.title)}</a></h2>
	              <p class="card-author">${escapeHtml(item.display_author || '브리핑웨이브 편집팀')}</p>
	              <p class="card-excerpt">${escapeHtml(item.excerpt)}</p>
	              <div class="tags">${(item.tags || []).map(tag=>`<a class="tag" href="./search.html?tag=${encodeURIComponent(tag)}">${escapeHtml(tag)}</a>`).join('')}</div>
	            </article>
	          `).join('');
          renderPagination(results.length, safePage);
	        }

        function renderSummary(results, products, query, category){
          const summary = document.getElementById('results-summary');
          const pieces = [];
          if(activeTag) pieces.push(`<strong>#${escapeHtml(activeTag)}</strong>`);
          if(query) pieces.push(`검색어 <strong>${escapeHtml(query)}</strong>`);
          if(category) pieces.push(`카테고리 <strong>${escapeHtml(category)}</strong>`);
          const scope = pieces.length ? pieces.join(' · ') : '전체 기사';
          if(results.length === 0 && products.length === 0){
            summary.innerHTML = `<span>${scope}</span><strong>0개 결과</strong>`;
            return;
          }
          const totalPages = Math.max(1, Math.ceil(results.length / resultsPerPage));
          const start = (currentPage - 1) * resultsPerPage + 1;
          const end = Math.min(results.length, currentPage * resultsPerPage);
          const articlePage = results.length ? ` · ${start}-${end} · ${currentPage}/${totalPages} 페이지` : '';
          summary.innerHTML = `<span>${scope}</span><strong>기사 ${results.length}개 · 상품 ${products.length}개${articlePage}</strong>`;
        }

        function renderPagination(totalResults, page){
          const nav = document.getElementById('search-pagination');
          if(!nav) return;
          const totalPages = Math.ceil(totalResults / resultsPerPage);
          if(totalPages <= 1){
            nav.innerHTML = '';
            nav.hidden = true;
            return;
          }
          nav.hidden = false;
          const winStart = Math.max(1, Math.min(page - 3, totalPages - 6));
          const winEnd = Math.min(totalPages, winStart + 6);
          const controls = [];
          if(page > 1){
            controls.push(`<button type="button" class="prev" data-page="${page - 1}">← 이전</button>`);
          }
          controls.push('<span class="pages">');
          for(let p = winStart; p <= winEnd; p++){
            if(p === page){
              controls.push(`<strong class="current">${p}</strong>`);
            }else{
              controls.push(`<button type="button" data-page="${p}">${p}</button>`);
            }
          }
          controls.push('</span>');
          if(page < totalPages){
            controls.push(`<button type="button" class="next" data-page="${page + 1}">다음 →</button>`);
          }
          nav.innerHTML = controls.join('');
        }

        function renderCategoryFilters(){
          const wrapper = document.querySelector('.category-filters');
          categories.forEach(category => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'chip';
            button.dataset.category = category;
            button.textContent = category;
            wrapper.appendChild(button);
          });
        }

        (async ()=>{
          const indexes = await loadIndexes();
          searchIndex.push(...indexes.articles);
          productIndex.push(...indexes.products);
          renderCategoryFilters();
          const input = document.getElementById('q');
          const suggestions = document.getElementById('suggestions');
          const sortControl = document.getElementById('sort');
          const categoryButtons = document.querySelector('.category-filters');
          const pagination = document.getElementById('search-pagination');
          let activeCategory = '';

          function update(page){
            const query = input.value.trim();
            const sortKey = sortControl.value;
            currentPage = page || 1;
            const results = filterResults(query, activeCategory, sortKey);
            const products = filterProducts(query);
            suggestions.textContent = buildSuggestionText(normalize(query), results);
            const totalPages = Math.max(1, Math.ceil(results.length / resultsPerPage));
            if(currentPage > totalPages) currentPage = totalPages;
            renderSummary(results, products, query, activeCategory);
            renderProducts(products);
            renderResults(results, currentPage);
            document.dispatchEvent(new CustomEvent('briefwave:content-updated'));
          }

          categoryButtons.addEventListener('click', event => {
            const target = event.target;
            if(target.tagName !== 'BUTTON') return;
            activeCategory = target.dataset.category || '';
            categoryButtons.querySelectorAll('button').forEach(btn => btn.classList.toggle('active', btn === target));
            update(1);
          });

          if(pagination){
            pagination.addEventListener('click', event => {
              const target = event.target.closest('button[data-page]');
              if(!target) return;
              update(parseInt(target.dataset.page, 10) || 1);
              document.getElementById('results-summary').scrollIntoView({behavior: 'smooth', block: 'start'});
            });
          }

          input.addEventListener('input', () => update(1));
          sortControl.addEventListener('change', () => update(1));

          // URL params: ?q=text and ?tag=tagname
          const urlParams = new URLSearchParams(window.location.search);
          const urlQ = urlParams.get('q');
          const urlTag = urlParams.get('tag');
          if(urlQ) input.value = urlQ;
          if(urlTag){
            activeTag = urlTag;
            renderTagOverview(activeTag);
            const badge = document.createElement('div');
            badge.className = 'tag-filter-badge';
            badge.innerHTML = '<span>태그 필터</span><strong>#' + escapeHtml(urlTag) + '</strong> <button type="button" id="clear-tag" aria-label="태그 필터 해제">×</button>';
            document.querySelector('.search-panel').appendChild(badge);
            document.getElementById('clear-tag').addEventListener('click', function(){
              activeTag = '';
              badge.remove();
              renderTagOverview('');
              const url = new URL(window.location);
              url.searchParams.delete('tag');
              window.history.replaceState({}, '', url);
              update(1);
            });
          } else {
            renderTagOverview('');
          }
          update(1);
        })();

        function searchText(item){
          return [item.title, item.excerpt, item.category].concat(item.tags || [], item.aliases || []).join(' ');
        }

        function productSearchText(product){
          return [product.name, '상품', '쇼핑'].concat(product.keywords || []).join(' ');
        }
        </script>
            '''
        )
        product_strip, bottom_recommend = self._common_product_widgets_html()
        content = product_strip + content + bottom_recommend
        self._write_html(
            "search.html",
            f"{self.site_title} 검색",
            content,
            active="검색",
            page_url=self._page_url("search.html"),
            description="브리핑웨이브에서 원하는 글을 빠르게 찾을 수 있는 검색 페이지입니다.",
            robots="noindex,follow",
            monetize=False,
        )

    def _write_global_government_pages(self, posts: list[Post]) -> None:
        public_posts = [post for post in posts if self._is_government_post(post)]
        latest_posts = public_posts[:36]
        alternates = {lang: self._page_url(copy["filename"]) for lang, copy in GOVERNMENT_GLOBAL_PAGES.items()}
        alternates["x-default"] = self._page_url(GOVERNMENT_GLOBAL_PAGES["en"]["filename"])

        for lang, copy in GOVERNMENT_GLOBAL_PAGES.items():
            items = "\n".join(self._global_government_item_html(post, lang) for post in latest_posts)
            if not items:
                items = '<p class="empty">No government press articles are available yet.</p>'
            content = f"""
        <article class="post global-search-page">
          <header class="search-hero">
            <p class="meta">{html.escape(copy["kicker"])}</p>
            <h1>{html.escape(copy["title"])}</h1>
            <p class="search-help">{html.escape(copy["intro"])}</p>
          </header>
          <section class="global-search-terms" aria-label="search terms">
            <strong>{html.escape(copy["lang_name"])}</strong>
            <span>{html.escape(copy["terms"])}</span>
          </section>
          <section class="global-post-list">
            {items}
          </section>
        </article>
            """
            self._write_html(
                copy["filename"],
                f'{copy["title"]} - {self.site_title}',
                content,
                active="검색",
                page_url=self._page_url(copy["filename"]),
                description=copy["description"],
                html_lang=lang,
                alternate_urls=alternates,
                robots="noindex,follow",
                monetize=False,
            )

    def _global_government_item_html(self, post: Post, lang: str) -> str:
        aliases = self._search_aliases(post)
        alias_text = ", ".join(aliases[:8])
        direction = ' dir="rtl"' if lang == "ar" else ""
        return f"""
            <article class="global-post-item"{direction}>
              <p class="meta">{post.date:%Y-%m-%d} · {html.escape(post.category)}</p>
              <h2><a href="./{html.escape(post.slug)}.html">{html.escape(post.title)}</a></h2>
              <p>{html.escape(post.excerpt)}</p>
              <p class="global-aliases">{html.escape(alias_text)}</p>
            </article>
        """

    @staticmethod
    def _is_government_post(post: Post) -> bool:
        return (
            any(tag in post.tags for tag in ("보도기사", "보도자료"))
            or post.slug.startswith(("krgov-", "mois-", "msit-", "mofe-", "mcst-", "khs-", "kh-"))
        )

    def _write_category_pages(self, posts: list[Post]) -> None:
        category_posts: dict[str, list[Post]] = {}
        for post in posts:
            category_posts.setdefault(post.category, []).append(post)

        ordered_categories: list[str] = []
        for category in self.categories:
            if category not in ordered_categories:
                ordered_categories.append(category)
        for category in sorted(category_posts):
            if category not in ordered_categories:
                ordered_categories.append(category)

        per_page = 9
        product_strip, bottom_recommend = self._common_product_widgets_html()
        for category in ordered_categories:
            all_posts = category_posts.get(category, [])
            total = len(all_posts)
            total_pages = max(1, (total + per_page - 1) // per_page)
            cat_base = self._category_page_filename(category)

            for page in range(1, total_pages + 1):
                chunk = all_posts[(page - 1) * per_page: page * per_page]
                cards = "\n".join(self._card_html(p) for p in chunk) \
                    or '<p class="empty">이 카테고리에는 아직 글이 없습니다.</p>'
                nav_html = self._pagination_html(page, total_pages, cat_base)
                stats = f" — {total}개 기사" if page == 1 else f" — {page}/{total_pages} 페이지"
                breadcrumb_items = [("홈", "./"), (category, f"./{cat_base}")]
                breadcrumb_html = self._breadcrumb_html(breadcrumb_items)
                content = f"""
            {breadcrumb_html}
            <section class="hero">
              <p class="hero-tagline"><strong>{html.escape(category)}</strong>{stats}</p>
            </section>
            {product_strip}
            <section class="grid">{cards}</section>
            {nav_html}
            {bottom_recommend}
            """
                filename = cat_base if page == 1 else f"{cat_base[:-5]}-{page}.html"
                self._write_html(
                    filename,
                    f"{category} - {self.site_title}",
                    content,
                    active=category,
                    page_url=self._page_url(filename),
                    description=f"{category} 관련 최신 글과 분석을 모아둔 페이지입니다.",
                    robots="index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1"
                    if page == 1 else "noindex,follow",
                    structured_data=[self._breadcrumb_schema(breadcrumb_items)],
                )

    def _write_bid_plan(self) -> None:
        templates = Path(__file__).with_name("templates")
        pages = (
            ("bid-plan.html", "입찰 준비 타임라인", "나라장터 공고 마감부터 서류 준비와 제출 일정을 역산하세요."),
            ("bid-plan-guide.html", "입찰 준비 타임라인 사용 안내", "공고를 불러와 준비 시간을 입력하고 결과를 읽는 방법을 예시로 안내합니다."),
        )
        for filename, title, description in pages:
            self._write_html(
                filename,
                title,
                (templates / filename).read_text(encoding="utf-8"),
                page_url=self._page_url(filename),
                description=description,
                monetize=False,
            )
        shutil.copyfile(templates / "bid-plan.js", self.public_dir / "bid-plan.js")

    def _write_static_pages(self) -> None:
        pages = {
            "about.html": {
                "title": "브리핑웨이브 소개",
                "description": "브리핑웨이브의 운영 목적과 콘텐츠 범위를 안내합니다.",
                "body": """
          <h1>브리핑웨이브 소개</h1>
          <p>브리핑웨이브는 정책, 기술, 생활, 지역 이슈를 독자가 빠르게 판단할 수 있도록 정리하는 정보형 블로그입니다.</p>
          <h2>무엇을 다루나요</h2>
          <p>정부와 공공기관 발표, 기술 서비스 변화, 생활 혜택, 여행·지역 정보를 원문 확인 경로와 함께 정리합니다. 단순 보도자료 재게시가 아니라 대상, 시점, 절차, 독자가 확인해야 할 조건을 중심으로 다시 편집합니다.</p>
          <h2>어떻게 작성하나요</h2>
          <p>공식 발표, 공개 자료, 신뢰할 수 있는 원문 링크를 우선 확인합니다. 직접 경험하지 않은 방문 후기나 구매 후기를 꾸며 쓰지 않으며, 출처에 없는 가격, 일정, 수치, 효능은 임의로 추가하지 않습니다.</p>
                """,
            },
            "editorial-policy.html": {
                "title": "편집정책",
                "description": "브리핑웨이브의 출처 표기, AI 활용, 수정 기준을 안내합니다.",
                "body": """
          <h1>편집정책</h1>
          <p>브리핑웨이브는 자동화 도구를 활용하더라도 독자가 실제로 확인할 수 있는 정보와 원문 링크를 중심으로 콘텐츠를 구성합니다.</p>
          <h2>출처와 검증</h2>
          <p>정책·공공기관 글은 공식 발표와 담당 기관 자료를 우선합니다. 기술·생활 글은 원문 기사, 공식 안내, 제품·서비스 공지를 기준으로 하며, 본문 하단에 참고 출처를 표시합니다.</p>
          <h2>AI 활용 원칙</h2>
          <p>AI는 초안 작성과 요약 보조에 사용될 수 있습니다. 다만 없는 경험, 없는 수치, 출처에 없는 단정 표현을 만들지 않도록 제한하고, 독자에게 필요한 확인 기준을 추가하는 방향으로 편집합니다.</p>
          <h2>광고와 편집 분리</h2>
          <p>광고 영역은 본문, 메뉴, 다운로드 링크처럼 보이지 않도록 구분해 표시합니다. 광고 클릭이나 조회를 유도하는 문구를 넣지 않으며, 편집 내용은 광고 게재 여부와 분리해 작성합니다.</p>
          <h2>수정과 삭제</h2>
          <p>오류, 오래된 정보, 출처 누락을 발견하면 확인 후 수정합니다. 문의는 contact 페이지의 연락처로 보내주세요.</p>
                """,
            },
            "privacy.html": {
                "title": "개인정보처리방침",
                "description": "브리핑웨이브의 개인정보 처리와 외부 서비스 사용을 안내합니다.",
                "body": """
          <h1>개인정보처리방침</h1>
          <p>브리핑웨이브는 회원가입 기능을 운영하지 않으며, 방문자가 댓글이나 계정을 통해 개인정보를 직접 제출하는 구조를 두고 있지 않습니다.</p>
          <h2>자동 수집 정보</h2>
          <p>사이트 품질 개선과 보안 확인을 위해 GitHub Pages, Google Analytics, Google Tag Manager, Google AdSense 등 외부 서비스가 접속 로그, 쿠키, 기기 정보, 페이지 이용 정보를 처리할 수 있습니다.</p>
          <h2>광고와 쿠키</h2>
          <p>Google AdSense가 승인되어 광고가 표시되는 경우 Google 및 파트너가 쿠키를 사용해 광고 측정, 부정 사용 방지, 맞춤 광고 제공을 처리할 수 있습니다. 사용자는 브라우저 설정, <a href="https://adssettings.google.com/" rel="nofollow noopener">Google 광고 설정</a>, <a href="https://policies.google.com/technologies/ads?hl=ko" rel="nofollow noopener">Google 광고 쿠키 안내</a>에서 맞춤 광고와 쿠키 사용을 관리할 수 있습니다.</p>
          <h2>외부 서비스</h2>
          <p>Google Analytics, Google Tag Manager, Google AdSense, GitHub Pages 등 외부 서비스는 각 서비스의 개인정보 처리방침과 보안 기준에 따라 데이터를 처리합니다. 브리핑웨이브는 회원가입, 결제, 댓글 기능을 직접 운영하지 않습니다.</p>
          <h2>문의</h2>
          <p>개인정보나 사이트 운영 관련 문의는 contact 페이지의 연락처로 보내주세요.</p>
                """,
            },
            "contact.html": {
                "title": "문의",
                "description": "브리핑웨이브 운영 문의와 오류 제보 방법을 안내합니다.",
                "body": """
          <h1>문의</h1>
          <p>오류 제보, 출처 정정, 게시 중단 요청, 제휴 문의는 아래 이메일로 보내주세요.</p>
          <h2>연락처</h2>
          <p><a href="mailto:jungteck@gmail.com">jungteck@gmail.com</a></p>
          <h2>빠른 확인을 위해</h2>
          <p>문의할 때는 문제가 있는 페이지 주소, 수정이 필요한 문장, 근거가 되는 공식 자료 링크를 함께 보내주시면 더 빠르게 확인할 수 있습니다.</p>
                """,
            },
        }
        for filename, page in pages.items():
            breadcrumb_items = [("홈", "./"), (page["title"], f"./{filename}")]
            breadcrumb_html = self._breadcrumb_html(breadcrumb_items)
            content = f"""
        <article class="post static-page">
          {breadcrumb_html}
          {page["body"]}
        </article>
            """
            self._write_html(
                filename,
                page["title"],
                content,
                active=None,
                page_url=self._page_url(filename),
                description=page["description"],
                structured_data=[self._breadcrumb_schema(breadcrumb_items)],
            )

    def _write_sitemap(self, posts: list[Post], index_posts: list[Post] | None = None) -> None:
        now = datetime.now()
        sitemap_posts = index_posts if index_posts is not None else posts

        def _is_noise_path(path: str) -> bool:
            normalized = "/" + path.strip().lstrip("/")
            stem = normalized.rsplit("/", 1)[-1].removesuffix(".html")
            return bool(
                re.search(r"-[0-9a-f]{8}$", stem, flags=re.I)
                or re.search(r"(?:^|/)page(?:/|[-_]?)\d+(?:\.html)?$", normalized, flags=re.I)
                or normalized.endswith("/404.html")
                or normalized.endswith("/search.html")
            )

        sitemap_posts = [
            post for post in sitemap_posts
            if not _is_noise_path(self._localized_post_filename(post, "ko"))
        ]

        def _sitemap_loc(loc: str) -> str:
            parts = urlsplit(loc)
            encoded_path = quote(parts.path, safe="/%")
            return urlunsplit((parts.scheme, parts.netloc, encoded_path, parts.query, parts.fragment))

        def _entry(
            loc: str,
            lastmod: datetime,
            changefreq: str,
            priority: str,
            alternates: dict[str, str] | None = None,
            image_url: str | None = None,
            image_caption: str | None = None,
        ) -> str:
            alternate_links = ""
            if alternates:
                alternate_links = "".join(
                    f"    <xhtml:link rel=\"alternate\" hreflang=\"{html.escape(lang)}\" href=\"{html.escape(_sitemap_loc(href))}\" />\n"
                    for lang, href in sorted(alternates.items())
                )
            image_link = ""
            if image_url:
                image_link = (
                    f"    <image:image>\n"
                    f"      <image:loc>{html.escape(_sitemap_loc(image_url))}</image:loc>\n"
                    f"      <image:caption>{html.escape(image_caption or self.site_title)}</image:caption>\n"
                    f"    </image:image>\n"
                )
            return (
                f"  <url>\n"
                f"    <loc>{html.escape(_sitemap_loc(loc))}</loc>\n"
                f"{alternate_links}"
                f"{image_link}"
                f"    <lastmod>{lastmod:%Y-%m-%d}</lastmod>\n"
                f"    <changefreq>{changefreq}</changefreq>\n"
                f"    <priority>{priority}</priority>\n"
                f"  </url>"
            )

        def _urlset(entries: list[str]) -> str:
            return (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                'xmlns:xhtml="http://www.w3.org/1999/xhtml" '
                'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
                + "\n".join(entries)
                + "\n</urlset>\n"
            )

        sitemap_files: list[str] = []

        static_entries: list[str] = []
        static_entries.append(_entry(self._page_url("index.html"), now, "daily", "1.0"))
        for filename in (
            "about.html", "editorial-policy.html", "privacy.html", "contact.html",
            "bid-plan.html", "bid-plan-guide.html",
        ):
            static_entries.append(_entry(self._page_url(filename), now, "monthly", "0.6"))
        if not self.adsense_review_mode:
            government_alternates = {lang: self._page_url(copy["filename"]) for lang, copy in GOVERNMENT_GLOBAL_PAGES.items()}
            government_alternates["x-default"] = self._page_url(GOVERNMENT_GLOBAL_PAGES["en"]["filename"])
            for lang, copy in GOVERNMENT_GLOBAL_PAGES.items():
                static_entries.append(_entry(
                    self._page_url(copy["filename"]),
                    now,
                    "daily",
                    "0.6",
                    government_alternates,
                ))

        category_posts: dict[str, list[Post]] = {}
        for post in sitemap_posts:
            category_posts.setdefault(post.category, []).append(post)
        for category, cposts in category_posts.items():
            cat_base = self._category_page_filename(category)
            if cposts:
                static_entries.append(_entry(self._page_url(cat_base), now, "daily", "0.8"))

        static_name = "sitemap-static.xml"
        (self.public_dir / static_name).write_text(_urlset(static_entries), encoding="utf-8")
        sitemap_files.append(static_name)

        def _post_entry(post: Post, changefreq: str, priority: str) -> str:
            return _entry(
                self._page_url(self._localized_post_filename(post, "ko")),
                post.date,
                changefreq,
                priority,
                self._post_alternate_urls(post),
                self._absolute_url(post.cover_image) if post.cover_image else None,
                post.cover_image_alt or post.title,
            )

        # Keep each post sitemap bounded. This makes large programmatic-SEO
        # backfills streamable and prevents one ever-growing XML allocation.
        sitemap_chunk_size = max(1, self._env_int("BLOG_SITEMAP_CHUNK_SIZE", 1000))
        post_chunks = [
            sitemap_posts[offset:offset + sitemap_chunk_size]
            for offset in range(0, len(sitemap_posts), sitemap_chunk_size)
        ]
        for index, chunk in enumerate(post_chunks, 1):
            entries = [
                _post_entry(
                    post,
                    "weekly" if index == 1 else "monthly",
                    "0.9" if index == 1 else "0.5",
                )
                for post in chunk
            ]
            chunk_name = f"sitemap-posts-{index}.xml"
            chunk_xml = _urlset(entries)
            (self.public_dir / chunk_name).write_text(chunk_xml, encoding="utf-8")
            # Preserve registered legacy sitemap endpoints without duplicating
            # their URLs inside the new master sitemap index.
            (self.public_dir / f"sitemap-post-{index}.xml").write_text(chunk_xml, encoding="utf-8")
            (self.public_dir / f"sitemap-{index}.xml").write_text(chunk_xml, encoding="utf-8")
            sitemap_files.append(chunk_name)

        # Keep the former priority sitemap as a compatibility alias, but only
        # numbered chunks are included in the new sitemap index.
        priority_entries = [
            _post_entry(post, "weekly", "0.9")
            for post in (post_chunks[0] if post_chunks else [])
        ]
        (self.public_dir / "sitemap-posts-priority.xml").write_text(
            _urlset(priority_entries), encoding="utf-8"
        )

        sitemap_index_entries = "\n".join(
            f"  <sitemap>\n"
            f"    <loc>{html.escape(_sitemap_loc(self._page_url(filename)))}</loc>\n"
            f"    <lastmod>{now:%Y-%m-%d}</lastmod>\n"
            f"  </sitemap>"
            for filename in sitemap_files
        )
        sitemap_index = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + sitemap_index_entries
            + "\n</sitemapindex>\n"
        )
        (self.public_dir / "sitemap.xml").write_text(sitemap_index, encoding="utf-8")
        (self.public_dir / "sitemap-index.xml").write_text(sitemap_index, encoding="utf-8")

    @staticmethod
    def _env_int(name: str, default: int) -> int:
        try:
            return int(os.getenv(name, str(default)))
        except ValueError:
            return default

    def _write_html(
        self,
        filename: str,
        title: str,
        content: str,
        active: str | None = None,
        page_url: str | None = None,
        description: str | None = None,
        og_image: str | None = None,
        og_type: str = "website",
        meta_extra: str = "",
        robots: str = "index,follow,max-image-preview:large,max-snippet:-1,max-video-preview:-1",
        structured_data: list[dict] | None = None,
        html_lang: str = "ko",
        alternate_urls: dict[str, str] | None = None,
        asset_prefix: str = "./",
        monetize: bool = True,
        og_image_width: int = 1200,
        og_image_height: int = 630,
        compact_runtime: bool = False,
    ) -> None:
        gtm_head = GTM_HEAD_HTML
        gtm_body = GTM_BODY_HTML
        ga_script = ""
        if self.ga_measurement_id:
            mid = html.escape(self.ga_measurement_id)
            ga_script = f"""
  <script>
    window.dataLayer = window.dataLayer || [];
    function gtag(){{dataLayer.push(arguments);}}
    gtag('js', new Date());
    gtag('config', '{mid}');
    function briefwaveLoadGtag(){{
      if(window.__briefwaveGtagLoading)return;
      window.__briefwaveGtagLoading=true;
      var script=document.createElement('script');
      script.async=true;
      script.defer=true;
      script.src='https://www.googletagmanager.com/gtag/js?id={mid}';
      document.head.appendChild(script);
    }}
    if('requestIdleCallback' in window){{
      requestIdleCallback(briefwaveLoadGtag, {{timeout: 2500}});
    }}else{{
      setTimeout(briefwaveLoadGtag, 1500);
    }}
  </script>"""

        adsense_script = ""
        if monetize:
            pub = html.escape(self.adsense_publisher_id or "ca-pub-3870943054399059")
            adsense_script = (
                f'\n  <meta name="google-adsense-account" content="{pub}">'
                f"""
  <script>
    (function(){{
      function loadAds(){{
        if(window.__briefwaveAdsLoading)return;
        window.__briefwaveAdsLoading=true;
        var s=document.createElement('script');
        s.async=true;
        s.defer=true;
        s.crossOrigin='anonymous';
        s.src='https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={pub}';
        document.head.appendChild(s);
      }}
      if('requestIdleCallback' in window){{
        requestIdleCallback(loadAds, {{timeout: 3000}});
      }}else{{
        setTimeout(loadAds, 1800);
      }}
    }})();
  </script>
"""
            )

        if compact_runtime:
            ga_script = ""
            if monetize:
                pub = html.escape(self.adsense_publisher_id or "ca-pub-3870943054399059")
                adsense_script = f'\n  <meta name="google-adsense-account" content="{pub}">'

        if page_url is None:
            page_url = self._page_url(filename)
        if description is None:
            description = self.site_description
        document_title = self._document_title(title)
        image_url = self._absolute_url(og_image or "og-default.png")
        og_image_tag = (
            f'\n  <meta property="og:image" content="{html.escape(image_url)}">'
            f'\n  <meta property="og:image:secure_url" content="{html.escape(image_url)}">'
            f'\n  <meta property="og:image:width" content="{og_image_width}">'
            f'\n  <meta property="og:image:height" content="{og_image_height}">'
            f'\n  <meta property="og:image:alt" content="{html.escape(title)}">'
        )
        logo_url = f"{self.site_url}/favicon-512x512.png"
        organization_schema = {
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": self.site_title,
            "url": self.site_url,
            "logo": logo_url,
        }
        website_schema = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": self.site_title,
            "alternateName": "BriefWave",
            "url": self.site_url,
            "inLanguage": "ko-KR",
            "potentialAction": {
                "@type": "SearchAction",
                "target": f"{self.site_url}/search.html?q={{search_term_string}}",
                "query-input": "required name=search_term_string",
            },
        }
        structured_items = [organization_schema, website_schema]
        if structured_data:
            structured_items.extend(structured_data)
        structured_scripts = []
        for item in structured_items:
            item_json = json.dumps(item, ensure_ascii=False).replace("</", "<\\/")
            structured_scripts.append(f'<script type="application/ld+json">{item_json}</script>')
        structured_json = "\n  ".join(structured_scripts)
        nav_html = self._nav_html(active, prefix=asset_prefix)
        footer_category_links = self._footer_category_links(asset_prefix)
        language_switcher = self._language_switcher_html()
        toss_product_runtime = self._toss_product_runtime_script()
        language_codes_json = json.dumps([code for code, _ in LANGUAGE_OPTIONS], ensure_ascii=False)
        language_aliases_json = json.dumps(LANGUAGE_BASE_ALIASES, ensure_ascii=False)
        alternate_link_tags = ""
        if alternate_urls:
            alternate_link_tags = "\n".join(
                f'  <link rel="alternate" hreflang="{html.escape(lang)}" href="{html.escape(url)}">'
                for lang, url in sorted(alternate_urls.items())
            )
            alternate_link_tags = "\n" + alternate_link_tags

        page = f"""<!doctype html>
<html lang="{html.escape(html_lang)}">
<head>
{gtm_head}
{ga_script}
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="preconnect" href="https://images.unsplash.com">
  <link rel="preconnect" href="https://images.pexels.com">
  <link rel="preconnect" href="https://cdn.pixabay.com">
  <title>{html.escape(document_title)}</title>
  <meta name="description" content="{html.escape(description)}">
  <meta name="robots" content="{html.escape(robots)}">
  <meta property="og:type" content="{html.escape(og_type)}">
  <meta property="og:locale" content="ko_KR">
  <meta property="og:site_name" content="{html.escape(self.site_title)}">
  <meta property="og:title" content="{html.escape(title)}">
  <meta property="og:description" content="{html.escape(description)}">
  <meta property="og:url" content="{html.escape(page_url)}">{og_image_tag}
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{html.escape(title)}">
  <meta name="twitter:description" content="{html.escape(description)}">
  <meta name="twitter:image" content="{html.escape(image_url)}">
  <meta name="naver-site-verification" content="474c602a51b653598de7203e9604b16da6381678">
  <meta name="theme-color" content="#0f766e">
  <link rel="icon" type="image/svg+xml" href="{asset_prefix}favicon.svg">
  <link rel="icon" type="image/png" sizes="48x48" href="{asset_prefix}favicon-48x48.png">
  <link rel="apple-touch-icon" sizes="180x180" href="{asset_prefix}apple-touch-icon.png">
  <link rel="manifest" href="{asset_prefix}site.webmanifest">
  <link rel="canonical" href="{html.escape(page_url)}">{alternate_link_tags}
  <link rel="preload" href="{asset_prefix}style.css" as="style" onload="this.onload=null;this.rel='stylesheet'">
  <noscript><link rel="stylesheet" href="{asset_prefix}style.css"></noscript>
  <link rel="alternate" type="application/rss+xml" href="{asset_prefix}feed.xml">
{meta_extra}
  {structured_json}{adsense_script}
</head>
<body>
{gtm_body}
  <header class="site-header">
    <div class="page-shell">
      <div class="header-top">
        <a class="brand" href="{self._home_href(asset_prefix)}" aria-label="{html.escape(self.site_title)}">
          <svg class="brand-icon" width="34" height="34" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
            <rect width="32" height="32" rx="7" fill="#0f766e"/>
            <rect x="6" y="7" width="20" height="2.8" rx="1.4" fill="white" opacity="0.92"/>
            <rect x="6" y="13" width="13" height="2.8" rx="1.4" fill="white" opacity="0.92"/>
            <path d="M6 22.5 Q9.5 18 13 22.5 Q16.5 27 20 22.5 Q23.5 18 26 22.5" stroke="white" stroke-width="2.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          </svg>
          <span class="brand-wordmark">
            <span class="brand-b">브리핑</span><span class="brand-w">웨이브</span>
          </span>
        </a>
        <div class="header-search">
          <input type="search" id="header-q" placeholder="기사·상품 검색..." autocomplete="off" aria-label="검색">
          <button class="search-btn" id="header-search-btn" type="button" aria-label="검색">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round">
              <circle cx="11" cy="11" r="7.5"/><line x1="21" y1="21" x2="16.3" y2="16.3"/>
            </svg>
          </button>
          <div id="header-results" class="header-dropdown" hidden></div>
        </div>
        {language_switcher}
      </div>
      {nav_html}
    </div>
  </header>
  <div class="page-shell">
    <main>{content}</main>
  </div>
  <footer class="site-footer">
    <div class="page-shell">
      <nav class="footer-links" aria-label="사이트 정보">
        <a href="{asset_prefix}about.html">소개</a>
        <a href="{asset_prefix}editorial-policy.html">편집정책</a>
        <a href="{asset_prefix}privacy.html">개인정보처리방침</a>
        <a href="{asset_prefix}contact.html">문의</a>
      </nav>
{footer_category_links}
      <p>© 2024 BriefWave. All rights reserved.</p>
    </div>
  </footer>
{toss_product_runtime}
  <script>
  (function(){{
    var q=document.getElementById('header-q'),box=document.getElementById('header-results');
    if(!q||!box)return;
    var idx=[],products=[];
    var assetPrefix='{asset_prefix}';
    fetch(assetPrefix+'search.json').then(function(r){{return r.json();}}).then(function(d){{idx=d;}}).catch(function(){{}});
    fetch(assetPrefix+'product-catalog.json').then(function(r){{return r.json();}}).then(function(d){{products=Object.keys(d).map(function(key){{return d[key];}});}}).catch(function(){{}});
    function norm(s){{return s.normalize('NFKC').toLowerCase();}}
    function searchText(item){{return [item.title,item.excerpt,item.category].concat(item.tags||[],item.aliases||[]).join(' ');}}
    function productText(item){{return [item.name,'상품','쇼핑'].concat(item.keywords||[]).join(' ');}}
    function esc(s){{return String(s).replace(/[&<>"']/g,function(c){{return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c];}});}}
    function run(){{
      var val=q.value.trim();
      if(!val){{box.innerHTML='';box.hidden=true;return;}}
      var n=norm(val);
      var articles=idx.filter(function(item){{
        return norm(searchText(item)).includes(n);
      }}).slice(0,4);
      var matchedProducts=products.filter(function(item){{return norm(productText(item)).includes(n);}}).slice(0,2);
      var res=articles.map(function(item){{
        var href=item.url ? assetPrefix+String(item.url).replace(/^\\.\\//,'') : assetPrefix+encodeURIComponent(item.slug)+'.html';
        return '<a class="hdr-item" href="'+esc(href)+'"><span class="hdr-title">'+esc(item.title)+'</span><span class="hdr-cat">기사 · '+esc(item.category)+'</span></a>';
      }})
        .concat(matchedProducts.map(function(item){{return '<a class="hdr-item" href="'+esc(item.url)+'" rel="sponsored nofollow noopener" target="_blank"><span class="hdr-title">'+esc(item.name)+'</span><span class="hdr-cat hdr-product">상품</span></a>';}}));
      if(!res.length){{box.innerHTML='<div class="hdr-item hdr-empty">검색 결과가 없습니다</div>';box.hidden=false;return;}}
      box.innerHTML=res.join('');
      box.hidden=false;
    }}
    var btn=document.getElementById('header-search-btn');
    q.addEventListener('input',run);
    q.addEventListener('keydown',function(e){{if(e.key==='Enter'&&q.value.trim())window.location.href=assetPrefix+'search.html?q='+encodeURIComponent(q.value.trim());}});
    q.addEventListener('focus',function(){{if(q.value.trim())run();}});
    if(btn)btn.addEventListener('click',function(){{if(q.value.trim())window.location.href=assetPrefix+'search.html?q='+encodeURIComponent(q.value.trim());else q.focus();}});
    document.addEventListener('click',function(e){{if(!q.contains(e.target)&&!box.contains(e.target)&&(!btn||!btn.contains(e.target)))box.hidden=true;}});
  }})();
  </script>
  <script>
  (function(){{
    document.querySelectorAll('[data-deadline]').forEach(function(badge){{
      var deadline=new Date(badge.getAttribute('data-deadline'));
      if(Number.isNaN(deadline.getTime()))return;
      var today=new Date(); today.setHours(0,0,0,0);
      var end=new Date(deadline); end.setHours(0,0,0,0);
      var days=Math.round((end-today)/86400000);
      badge.textContent=days<0?'마감':(days===0?'오늘 마감':'D-'+days);
      badge.classList.toggle('is-today',days===0);
      badge.classList.toggle('is-closed',days<0);
    }});
  }})();
  </script>
  <script>
  (function(){{
    var rotations=document.querySelectorAll('[data-product-rotation]');
    if(!rotations.length)return;
    var catalogUrl=rotations[0].getAttribute('data-product-catalog')||'./product-catalog.json';
    fetch(catalogUrl).then(function(response){{return response.json();}}).then(function(catalog){{
      rotations.forEach(function(host){{
        var data=host.querySelector('.product-rotation-candidates');
        if(!data)return;
        var candidates=[];
        try{{candidates=JSON.parse(data.textContent||'[]');}}catch(error){{return;}}
        candidates=candidates.filter(function(code){{return catalog[code]&&catalog[code].html;}});
        if(candidates.length<2)return;
        var storageKey='briefwave-product:'+host.getAttribute('data-product-rotation');
        var previous='';
        try{{previous=sessionStorage.getItem(storageKey)||'';}}catch(error){{}}
        var currentLink=host.querySelector('.product-recommendation-link');
        var current=currentLink?(currentLink.getAttribute('href')||'').split('/').pop():'';
        var excluded=previous||current;
        var choices=candidates.filter(function(code){{return code!==excluded;}});
        if(!choices.length)choices=candidates;
        var selected=choices[Math.floor(Math.random()*choices.length)];
        var currentCard=host.querySelector('.product-recommendation');
        if(currentCard)currentCard.outerHTML=catalog[selected].html;
        try{{sessionStorage.setItem(storageKey,selected);}}catch(error){{}}
      }});
    }}).catch(function(){{}});
  }})();
  </script>
  <script>
  (function(){{
    var sourceLang='ko';
    var supportedLanguages={language_codes_json};
    var languageAliases={language_aliases_json};
    var select=document.getElementById('language-select');
    function cookieValue(name){{
      var parts=document.cookie.split(';');
      for(var i=0;i<parts.length;i++){{
        var part=parts[i].trim();
        if(part.indexOf(name+'=')===0)return decodeURIComponent(part.slice(name.length+1));
      }}
      return '';
    }}
    function setCookie(name,value){{
      var maxAge='; max-age=31536000';
      var base=name+'='+encodeURIComponent(value)+'; path=/'+maxAge+'; SameSite=Lax';
      document.cookie=base;
      var host=location.hostname;
      if(host.indexOf('.')>-1){{
        document.cookie=name+'='+encodeURIComponent(value)+'; path=/; domain=.'+host+'; max-age=31536000; SameSite=Lax';
      }}
    }}
    function clearCookie(name){{
      document.cookie=name+'=; path=/; max-age=0; SameSite=Lax';
      var host=location.hostname;
      if(host.indexOf('.')>-1){{
        document.cookie=name+'=; path=/; domain=.'+host+'; max-age=0; SameSite=Lax';
      }}
    }}
    function currentLang(){{
      var raw=cookieValue('googtrans');
      var match=raw.match(/^\\/(?:auto|ko)\\/([^/]+)$/);
      return match ? match[1] : sourceLang;
    }}
    function loadTranslateScript(){{
      if(window.__briefwaveTranslateLoading)return;
      window.__briefwaveTranslateLoading=true;
      var script=document.createElement('script');
      script.src='https://translate.google.com/translate_a/element.js?cb=googleTranslateElementInit';
      script.defer=true;
      document.head.appendChild(script);
    }}
    function loadTranslateWhenQuiet(){{
      if('requestIdleCallback' in window){{
        requestIdleCallback(loadTranslateScript, {{timeout: 3500}});
      }}else{{
        setTimeout(loadTranslateScript, 2200);
      }}
    }}
    function normalizeLanguage(code){{
      if(!code)return '';
      var cleaned=String(code).trim();
      if(!cleaned)return '';
      if(supportedLanguages.indexOf(cleaned)>-1)return cleaned;
      var base=cleaned.split('-')[0];
      if(languageAliases[base])return languageAliases[base];
      for(var i=0;i<supportedLanguages.length;i++){{
        if(supportedLanguages[i].split('-')[0]===base)return supportedLanguages[i];
      }}
      return '';
    }}
    function detectPreferredLanguage(){{
      var langs=(navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language||'']);
      for(var i=0;i<langs.length;i++){{
        var lang=normalizeLanguage(langs[i]);
        if(lang&&lang!==sourceLang)return lang;
      }}
      return sourceLang;
    }}
    var storedChoice=localStorage.getItem('briefwave-language-choice')||'';
    var cookieLang=currentLang();
    var initialLang=cookieLang;
    if(cookieLang===sourceLang&&!storedChoice){{
      initialLang=detectPreferredLanguage();
      if(initialLang!==sourceLang)setCookie('googtrans','/'+sourceLang+'/'+initialLang);
    }}
    if(select){{
      select.value=initialLang;
      select.addEventListener('change',function(){{
        var lang=select.value;
        localStorage.setItem('briefwave-language-choice',lang);
        if(lang===sourceLang){{
          clearCookie('googtrans');
        }}else{{
          setCookie('googtrans','/'+sourceLang+'/'+lang);
        }}
        location.reload();
      }});
      select.addEventListener('focus', loadTranslateScript, {{once:true}});
      select.addEventListener('pointerdown', loadTranslateScript, {{once:true}});
    }}
    window.googleTranslateElementInit=function(){{
      if(!window.google||!window.google.translate)return;
      new window.google.translate.TranslateElement({{
        pageLanguage: sourceLang,
        includedLanguages: '{",".join(code for code, _ in LANGUAGE_OPTIONS)}',
        autoDisplay: false,
        layout: window.google.translate.TranslateElement.InlineLayout.SIMPLE
      }}, 'google_translate_element');
    }};
    if(initialLang!==sourceLang){{
      loadTranslateScript();
    }}else{{
      loadTranslateWhenQuiet();
    }}
  }})();
  </script>
</body>
</html>
"""
        if compact_runtime:
            footer_end = page.index("</footer>") + len("</footer>")
            body_end = page.rindex("</body>")
            page = (
                page[:footer_end]
                + f'\n<script src="{asset_prefix}netflix-runtime.js" defer></script>\n'
                + page[body_end:]
            )
            page = re.sub(r">\s+<", "><", page)
        target = self.public_dir / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page, encoding="utf-8")

    def _write_css(self) -> None:
        css = """
:root {
  --bg: #f7f5ef;
  --ink: #232323;
  --muted: #6b675e;
  --line: #ded8ca;
  --accent: #0f766e;
  --paper: #fffdf8;
}

/* ── reset ── */
*, *::before, *::after { box-sizing: border-box; }
img { max-width: 100%; height: auto; display: block; }

/* ── base ── */
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: clamp(0.95rem, 2.5vw, 1.05rem);
  line-height: 1.75;
  -webkit-text-size-adjust: 100%;
}
main {
  width: min(1040px, 100% - 32px);
  margin: 0 auto;
  padding: 0 0 48px;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* ── hero ── */
.hero { padding: 12px 0 10px; border-bottom: 1px solid var(--line); }
.hero-tagline { margin: 0 0 4px; font-size: 1rem; color: var(--muted); word-break: keep-all; }
.hero-stats { margin: 0; font-size: 0.82rem; color: var(--muted); opacity: .7; }
.meta { margin: 0 0 6px; color: var(--muted); font-size: 0.82rem; display: flex; align-items: center; gap: 6px; }
.cat-badge { background: var(--bg); border: 1px solid var(--line); border-radius: 4px; padding: 1px 6px; font-size: 0.75rem; color: var(--muted); white-space: nowrap; }
.byline {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 14px;
  color: var(--muted);
  font-size: 0.88rem;
}
.byline strong {
  color: var(--ink);
}
.author-avatar {
  width: 28px;
  height: 28px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  background: #e8f4ef;
  color: var(--accent);
  font-size: 0.82rem;
  font-weight: 800;
}

/* ── slim hero (index page) ── */
.hero-slim { padding: 14px 0 12px; border-bottom: 1px solid var(--line); }
.hero-tagline { margin: 0; color: var(--muted); font-size: 0.82rem; letter-spacing: 0.02em; }

.page-shell { width: min(1040px, 100% - 32px); margin: 0 auto; }
.site-header { background: var(--paper); border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 100; }
.site-header .page-shell { padding: 12px 0 0; }
.header-top { display: flex; align-items: center; gap: 14px; padding-bottom: 10px; }

/* ── brand logo ── */
.brand { display: flex; align-items: center; gap: 8px; flex-shrink: 0; text-decoration: none; line-height: 1; }
.brand:hover { text-decoration: none; }
.brand-icon { display: block; flex-shrink: 0; width: 1.75rem; height: 1.75rem; }
.brand-wordmark { display: flex; align-items: baseline; }
.brand-b { font-size: 1.25rem; font-weight: 500; color: var(--ink); letter-spacing: -0.02em; }
.brand-w { font-size: 1.25rem; font-weight: 800; color: var(--accent); letter-spacing: -0.04em; }

/* ── header search ── */
.header-search { flex: 1; position: relative; max-width: 440px; display: flex; align-items: stretch; height: 36px; }
.header-search input[type="search"] { flex: 1; min-width: 0; height: 36px; padding: 0 14px; border: 1px solid var(--line); border-right: none; border-radius: 999px 0 0 999px; background: var(--paper); font-size: 0.88rem; color: var(--ink); outline: none; transition: border-color .2s; -webkit-appearance: none; box-sizing: border-box; }
.header-search input[type="search"]:focus { border-color: var(--accent); }
.header-search input[type="search"]:focus + .search-btn { border-color: var(--accent); background: var(--accent); color: #fff; }
.search-btn { flex-shrink: 0; display: flex; align-items: center; justify-content: center; width: 42px; height: 36px; border: 1px solid var(--line); border-left: none; border-radius: 0 999px 999px 0; background: var(--bg); color: var(--muted); cursor: pointer; transition: background .2s, color .2s, border-color .2s; padding: 0; }
.search-btn:hover { background: var(--accent); color: #fff; border-color: var(--accent); }
.header-dropdown { position: absolute; top: calc(100% + 6px); left: 0; right: 0; background: var(--paper); border: 1px solid var(--line); border-radius: 10px; box-shadow: 0 4px 20px rgba(0,0,0,.1); z-index: 200; overflow: hidden; }
.hdr-item { display: flex; align-items: center; gap: 10px; padding: 10px 16px; color: var(--ink); text-decoration: none; border-bottom: 1px solid var(--line); transition: background .15s; font-size: 0.88rem; }
.hdr-item:last-child { border-bottom: none; }
.hdr-item:hover { background: var(--bg); }
.hdr-title { flex: 1; line-height: 1.4; word-break: keep-all; }
.hdr-cat { color: var(--muted); font-size: 0.75rem; flex-shrink: 0; }
.hdr-empty { color: var(--muted); justify-content: center; }
.language-switcher { flex-shrink: 0; position: relative; height: 36px; }
.language-switcher select {
  width: 116px;
  height: 36px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--paper);
  color: var(--ink);
  font: inherit;
  font-size: 0.82rem;
  padding: 0 30px 0 12px;
  cursor: pointer;
  outline: none;
}
.language-switcher select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(15,118,110,.12); }
.translate-host {
  position: absolute;
  left: -9999px;
  top: auto;
  width: 1px;
  height: 1px;
  overflow: hidden;
}
body > .skiptranslate,
.goog-te-banner-frame,
.goog-te-balloon-frame { display: none !important; }
body { top: 0 !important; }
.dashboard-link { flex-shrink: 0; color: var(--muted); font-size: 0.85rem; padding: 7px 14px; border: 1px solid var(--line); border-radius: 999px; white-space: nowrap; transition: background .2s, color .2s, border-color .2s; }
.dashboard-link:hover, .dashboard-link.active { background: var(--accent); color: #fff; border-color: var(--accent); text-decoration: none; }

/* category tab nav */
.site-nav { display: flex; gap: 0; overflow-x: auto; -webkit-overflow-scrolling: touch; scrollbar-width: none; }
.site-nav::-webkit-scrollbar { display: none; }
.site-nav a { color: var(--muted); padding: 9px 18px; font-size: 0.9rem; font-weight: 500; border-bottom: 2px solid transparent; transition: color .2s, border-color .2s; white-space: nowrap; text-decoration: none; display: block; }
.site-nav a:hover { color: var(--ink); }
.site-nav a.active { color: var(--accent); border-bottom-color: var(--accent); font-weight: 800; }

/* resilient 404 page with client-side article recommendations */
.error-container { max-width: 960px; margin: 54px auto 72px; padding: 0 20px; text-align: center; }
.error-code { margin: 0 0 4px; color: var(--accent); font-size: clamp(3.6rem, 12vw, 7rem); font-weight: 900; line-height: 1; letter-spacing: -.07em; opacity: .14; }
.error-title { margin: -18px 0 12px; color: var(--ink); font-size: clamp(1.8rem, 5vw, 2.6rem); line-height: 1.25; word-break: keep-all; }
.error-desc { margin: 0 auto 36px; color: var(--muted); font-size: 1.04rem; line-height: 1.75; word-break: keep-all; }
.error-recommendations { min-height: 330px; margin: 0 0 36px; }
.error-recommendations h2 { margin: 0 0 18px; font-size: 1.25rem; text-align: left; }
.random-posts-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; text-align: left; }
.error-post-card { min-width: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 14px; background: var(--paper); box-shadow: 0 8px 24px rgba(30,41,59,.07); transition: transform .2s ease, box-shadow .2s ease; }
.error-post-card:hover { transform: translateY(-5px); box-shadow: 0 14px 30px rgba(30,41,59,.13); }
.error-post-card > a { display: flex; height: 100%; flex-direction: column; color: inherit; text-decoration: none; }
.error-post-thumb { display: block; width: 100%; aspect-ratio: 16 / 9; object-fit: cover; background: #edf4f2; }
.error-post-placeholder { display: grid; place-items: center; color: var(--accent); font-weight: 800; }
.error-post-info { display: block; padding: 15px 16px 18px; }
.error-post-category { display: block; margin-bottom: 7px; color: var(--accent); font-size: .78rem; font-weight: 800; }
.error-post-title { margin: 0; color: var(--ink); font-size: 1.02rem; line-height: 1.48; word-break: keep-all; }
.home-btn { display: inline-flex; min-height: 46px; align-items: center; justify-content: center; padding: 0 24px; border-radius: 9px; background: var(--ink); color: #fff; font-weight: 800; text-decoration: none; transition: background .2s ease, transform .2s ease; }
.home-btn:hover { background: var(--accent); color: #fff; text-decoration: none; transform: translateY(-2px); }
.error-post-skeleton { box-shadow: none; pointer-events: none; }
.error-post-skeleton:hover { transform: none; box-shadow: none; }
.error-post-skeleton .error-post-thumb, .error-skeleton-line { background: linear-gradient(90deg,#eef2f1 25%,#f8faf9 45%,#eef2f1 65%); background-size: 300% 100%; animation: error-skeleton-pulse 1.4s ease infinite; }
.error-skeleton-line { display: block; width: 100%; height: 13px; margin-top: 9px; border-radius: 999px; }
.error-skeleton-line.short { width: 38%; margin-top: 0; }
.error-posts-empty { grid-column: 1 / -1; padding: 30px; color: var(--muted); text-align: center; }
@keyframes error-skeleton-pulse { from { background-position: 100% 0; } to { background-position: 0 0; } }
@media (max-width: 720px) {
  .error-container { margin: 34px auto 54px; padding: 0; }
  .error-title, .error-desc, .error-recommendations h2 { margin-right: 16px; margin-left: 16px; }
  .error-code { font-size: 5rem; }
  .error-title { margin-top: -12px; }
  .random-posts-grid { display: flex; gap: 14px; overflow-x: auto; padding: 0 16px 16px; scroll-snap-type: x mandatory; scrollbar-width: none; }
  .random-posts-grid::-webkit-scrollbar { display: none; }
  .error-post-card { flex: 0 0 min(82vw, 310px); scroll-snap-align: start; }
  .error-recommendations { min-height: 344px; }
  .home-btn { width: calc(100% - 32px); }
}
@media (prefers-reduced-motion: reduce) {
  .error-post-card, .home-btn { transition: none; }
  .error-post-skeleton .error-post-thumb, .error-skeleton-line { animation: none; }
}

/* clickable tags */
a.tag { text-decoration: none; }
a.tag:hover { background: var(--accent); color: #fff; border-color: var(--accent); }

/* tag filter badge */
.tag-filter-badge { display: inline-flex; align-items: center; gap: 8px; background: #123b36; color: #fff; border-radius: 999px; padding: 7px 12px; font-size: 0.85rem; margin-top: 12px; box-shadow: 0 8px 18px rgba(15,118,110,.16); }
.tag-filter-badge span { color: rgba(255,255,255,.72); font-size: 0.78rem; }
.tag-filter-badge button { width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; background: rgba(255,255,255,.14); border: none; border-radius: 999px; color: #fff; cursor: pointer; font-size: 1rem; padding: 0; line-height: 1; }
.tag-filter-badge button:hover { background: rgba(255,255,255,.24); }

/* global government search pages */
.global-search-page { max-width: 920px; margin: 0 auto; }
.global-search-terms {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 18px 0 8px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
  color: var(--muted);
  font-size: 0.9rem;
}
.global-search-terms strong { color: var(--accent); }
.global-post-list { display: grid; gap: 12px; margin-top: 16px; }
.global-post-item {
  padding: 16px 18px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
}
.global-post-item h2 {
  margin: 0 0 8px;
  font-size: clamp(1rem, 2.6vw, 1.16rem);
  line-height: 1.42;
  word-break: keep-all;
}
.global-post-item p { margin: 0 0 8px; color: var(--muted); font-size: 0.9rem; line-height: 1.65; }
.global-post-item .global-aliases { margin-bottom: 0; color: #7a7468; font-size: 0.78rem; }
.localized-notice {
  margin: 10px 0 14px;
  color: var(--muted);
  font-size: 0.95rem;
  line-height: 1.7;
}
.localized-keywords {
  margin: 16px 0 20px;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
  color: var(--muted);
  font-size: 0.86rem;
}
.localized-keywords strong {
  display: block;
  margin-bottom: 6px;
  color: var(--accent);
}
.localized-keywords p { margin: 0; color: var(--muted); }
.read-original {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 38px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-weight: 700;
  font-size: 0.9rem;
}
.read-original:hover { text-decoration: none; filter: brightness(.94); }

/* footer */
.site-footer { border-top: 1px solid var(--line); background: var(--paper); margin-top: 32px; }
.site-footer .page-shell { padding: 24px 0; text-align: center; color: var(--muted); font-size: 0.82rem; }
.footer-links { display: flex; justify-content: center; flex-wrap: wrap; gap: 8px 16px; margin-bottom: 8px; }
.footer-links a { color: var(--muted); }
.footer-links a:hover { color: var(--accent); }
.footer-category-links {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin: 0 0 10px;
}
.footer-category-links a { color: var(--muted); font-size: 0.78rem; }
.footer-category-links a:hover { color: var(--accent); }

/* ── breadcrumb ── */
.breadcrumb { margin: 0 0 14px; color: var(--muted); font-size: 0.82rem; }
.breadcrumb ol { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
.breadcrumb li { display: inline-flex; align-items: center; min-width: 0; }
.breadcrumb li + li::before { content: "/"; margin-right: 6px; color: #9b9589; }
.breadcrumb a { color: var(--muted); }
.breadcrumb span[aria-current="page"] { color: var(--ink); }

/* ── index grid ── */
.recommended-posts {
  min-height: 430px;
  margin: 18px 0 6px;
  padding: 22px;
  overflow: hidden;
  border: 1px solid #d8e7e3;
  border-radius: 18px;
  background: linear-gradient(145deg, #f1faf7 0%, #fffdf8 62%, #fff 100%);
}
.recommended-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 18px; margin-bottom: 14px; }
.recommended-heading-copy { min-width: 0; }
.recommended-kicker { margin: 0; color: var(--accent); font-size: .7rem; font-weight: 900; letter-spacing: .14em; }
.recommended-heading h2 { margin: 0; font-size: clamp(1.08rem, 2.2vw, 1.42rem); line-height: 1.4; word-break: keep-all; }
.recommended-refresh-button { display: inline-flex; min-height: 38px; flex: 0 0 auto; align-items: center; justify-content: center; gap: 5px; padding: 0 15px; border: 1px solid #bdd8d1; border-radius: 999px; background: rgba(255,255,255,.9); color: #365b55; font: inherit; font-size: .82rem; font-weight: 800; cursor: pointer; transition: color .18s ease, background .18s ease, border-color .18s ease, transform .18s ease; }
.recommended-refresh-button:hover { border-color: var(--accent); background: var(--accent); color: #fff; }
.recommended-refresh-button:active { transform: scale(.97); }
.recommended-refresh-button:focus-visible { outline: 3px solid rgba(15,118,110,.24); outline-offset: 2px; }
.recommended-refresh-button:disabled { cursor: wait; opacity: .68; }
.recommended-tabs { display: flex; gap: 7px; margin-bottom: 16px; overflow-x: auto; scrollbar-width: none; }
.recommended-tabs::-webkit-scrollbar { display: none; }
.recommended-tab { min-height: 34px; padding: 0 14px; border: 1px solid #bdd8d1; border-radius: 999px; background: rgba(255,255,255,.88); color: #365b55; font: inherit; font-size: .8rem; font-weight: 800; white-space: nowrap; cursor: pointer; transition: color .18s ease, background .18s ease, border-color .18s ease; }
.recommended-tab:hover, .recommended-tab[aria-selected="true"] { border-color: var(--accent); background: var(--accent); color: #fff; }
.recommended-tab:focus-visible { outline: 3px solid rgba(15,118,110,.24); outline-offset: 2px; }
.recommended-grid { display: grid; min-height: 292px; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.recommended-grid.is-refreshing { animation: recommended-refresh .3s ease both; }
.recommended-card { min-width: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 13px; background: var(--paper); box-shadow: 0 5px 18px rgba(31,79,69,.07); }
.recommended-card > a { display: flex; height: 100%; flex-direction: column; color: var(--ink); text-decoration: none; }
.recommended-card-media { display: block; aspect-ratio: 16 / 9; overflow: hidden; background: #e9f1ef; }
.recommended-card-media img { display: block; width: 100%; height: 100%; object-fit: cover; transition: transform .28s ease; }
.recommended-card:hover .recommended-card-media img { transform: scale(1.045); }
.recommended-card-placeholder { display: grid; place-items: center; color: var(--accent); font-size: .78rem; font-weight: 900; letter-spacing: .05em; }
.recommended-card-body { display: flex; flex: 1; flex-direction: column; align-items: flex-start; gap: 7px; padding: 12px; }
.recommended-card-badge { padding: 3px 8px; border-radius: 999px; background: #e7f5f1; color: #0b675f; font-size: .68rem; font-weight: 900; }
.recommended-card h3 { display: -webkit-box; margin: 0; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: .92rem; line-height: 1.42; word-break: keep-all; }
.recommended-card-summary { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; color: var(--muted); font-size: .76rem; line-height: 1.5; }
.recommended-skeleton { overflow: hidden; border: 1px solid var(--line); border-radius: 13px; background: var(--paper); }
.recommended-skeleton-image, .recommended-skeleton-line { display: block; background: linear-gradient(90deg, #edf1ef 25%, #f8faf9 45%, #edf1ef 65%); background-size: 250% 100%; animation: recommended-shimmer 1.25s infinite linear; }
.recommended-skeleton-image { aspect-ratio: 16 / 9; }
.recommended-skeleton-line { height: 12px; margin: 14px 12px 0; border-radius: 999px; }
.recommended-skeleton-line.short { width: 42%; margin-top: 16px; }
@keyframes recommended-shimmer { to { background-position: -250% 0; } }
@keyframes recommended-refresh { from { opacity: .35; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
@media (prefers-reduced-motion: reduce) {
  .recommended-skeleton-image, .recommended-skeleton-line { animation: none; }
  .recommended-card-media img, .recommended-refresh-button { transition: none; }
  .recommended-grid.is-refreshing { animation: none; }
}
@media (max-width: 720px) {
  .recommended-posts { min-height: 400px; margin: 14px -16px 4px; padding: 18px 16px; border-right: 0; border-left: 0; border-radius: 0; }
  .recommended-heading { display: block; }
  .recommended-kicker { margin-bottom: 4px; }
  .recommended-refresh-button { width: 100%; margin-top: 12px; }
  .recommended-grid { min-height: 274px; grid-template-columns: repeat(4, minmax(240px, 78vw)); overflow-x: auto; padding: 1px 1px 8px; scroll-snap-type: x mandatory; scrollbar-width: none; }
  .recommended-grid::-webkit-scrollbar { display: none; }
  .recommended-card, .recommended-skeleton { scroll-snap-align: start; }
}
.home-notices { padding: 14px 0 16px; border-bottom: 1px solid var(--line); }
.home-notices-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; column-gap: 12px; margin-bottom: 10px; }
.home-notices-heading h2 { margin: 0; font-size: 1rem; }
.home-notice-actions { display: flex; flex-wrap: wrap; column-gap: 16px; }
.bid-plan-link { display: inline-flex; align-items: center; min-height: 44px; color: var(--accent); font-size: .87rem; font-weight: 750; }
.bid-card > .bid-plan-link { margin: 0 16px; }
.home-notice-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
.home-notice-card { display: flex; flex-direction: column; gap: 5px; min-width: 0; padding: 12px 14px; border: 1px solid var(--line); border-radius: 9px; background: var(--paper); color: var(--ink); }
.home-notice-card:hover { text-decoration: none; border-color: var(--accent); }
.home-notice-card span, .home-notice-card small { color: var(--muted); font-size: .74rem; }
.home-notice-card strong { line-height: 1.38; }
.home-notice-card small { line-height: 1.45; }
.home-products {
  padding: 14px 0 12px;
  border-bottom: 1px solid var(--line);
}
.home-products-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 9px;
}
.home-products-heading h2 { margin: 0; font-size: 1rem; line-height: 1.35; }
.home-products-heading > span { color: var(--muted); font-size: 0.74rem; }
.home-products-intro { margin: 0 0 10px; padding: 9px 11px; border-left: 4px solid #3182f6; border-radius: 7px; background: #edf6ff; color: #174f91; font-size: .8rem; line-height: 1.55; }
.home-products-intro strong { color: #0b57b7; }
.home-product-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 1px 1px 7px;
}
.home-product-card {
  min-width: 0;
  display: flex;
  align-items: stretch;
  flex-direction: column;
  gap: 10px;
  padding: 10px;
  color: var(--ink);
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 10px;
  scroll-snap-align: start;
  text-decoration: none;
  transition: border-color .15s, box-shadow .15s;
}
.home-product-card[hidden] { display: none; }
.home-product-card:hover { border-color: var(--accent); box-shadow: 0 3px 14px rgba(0,0,0,.07); text-decoration: none; }
.home-product-image,
.home-product-image-placeholder { width: 100%; aspect-ratio: 4 / 3; border-radius: 8px; background: #f3f6fb; }
.home-product-image { display: block; object-fit: contain; }
.home-product-image-placeholder { display: grid; place-items: center; color: #6b7a90; font-size: 2rem; }
.home-product-info { min-width: 0; display: flex; flex: 1; flex-direction: column; gap: 5px; }
.home-product-badge { align-self: flex-start; padding: 2px 7px; border-radius: 999px; background: #e8f3ff; color: #1261c9; font-size: .66rem; font-weight: 800; }
.home-product-name {
  min-width: 0;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  font-size: .84rem;
  font-weight: 700;
  line-height: 1.35;
  word-break: keep-all;
}
.home-product-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 3px 8px; font-size: .76rem; line-height: 1.3; }
.home-product-price { color: var(--ink); font-weight: 700; }
.home-product-price strong { color: #e5484d; }
.home-product-rating { color: var(--muted); }
.home-product-cta { color: #1769d2; font-size: .74rem; font-weight: 800; }
.home-products-disclosure { margin: 5px 0 0; color: var(--muted); font-size: .68rem; line-height: 1.45; }
.bottom-recommend-widget {
  margin: 34px 0 6px;
  padding: 24px;
  overflow: hidden;
  border: 1px solid #cfe0fb;
  border-radius: 18px;
  background: linear-gradient(145deg, #f7fbff 0%, #eef5ff 54%, #fff 100%);
  box-shadow: 0 12px 32px rgba(28, 87, 160, .1);
}
.bottom-recommend-heading { max-width: 760px; margin-bottom: 18px; }
.bottom-recommend-kicker { margin: 0 0 6px; color: #1769d2; font-size: .7rem; font-weight: 900; letter-spacing: .12em; }
.bottom-recommend-heading h2 { margin: 0 0 7px; color: #16365f; font-size: clamp(1.1rem, 2.2vw, 1.45rem); line-height: 1.4; word-break: keep-all; }
.bottom-recommend-heading > p:last-child { margin: 0; color: #52657c; font-size: .86rem; line-height: 1.6; word-break: keep-all; }
.bottom-recommend-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.bottom-recommend-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  color: var(--ink);
  border: 1px solid #d9e3f1;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 5px 16px rgba(35, 67, 109, .08);
  text-decoration: none;
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;
}
.bottom-recommend-card[hidden] { display: none; }
.bottom-recommend-card:hover { transform: translateY(-3px); border-color: #3182f6; box-shadow: 0 12px 24px rgba(35, 96, 173, .16); text-decoration: none; }
.bottom-recommend-media { position: relative; display: block; padding: 10px 10px 0; }
.bottom-recommend-image,
.bottom-recommend-image-placeholder { width: 100%; aspect-ratio: 3 / 2; border-radius: 10px; background: #f4f7fb; }
.bottom-recommend-image { display: block; object-fit: contain; }
.bottom-recommend-image-placeholder { display: grid; place-items: center; color: #64748b; font-size: 2.4rem; }
.bottom-recommend-shipping { position: absolute; top: 18px; left: 18px; padding: 4px 8px; border-radius: 999px; background: rgba(17, 24, 39, .86); color: #fff; font-size: .66rem; font-weight: 800; backdrop-filter: blur(4px); }
.bottom-recommend-body { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 7px; padding: 13px; }
.bottom-recommend-badge { align-self: flex-start; padding: 3px 8px; border-radius: 999px; background: #fff0df; color: #b45309; font-size: .68rem; font-weight: 900; }
.bottom-recommend-name { display: -webkit-box; min-height: 2.8em; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: .9rem; font-weight: 800; line-height: 1.4; word-break: keep-all; }
.bottom-recommend-meta { display: flex; min-height: 1.35em; align-items: center; flex-wrap: wrap; gap: 4px 8px; font-size: .78rem; }
.bottom-recommend-price { font-weight: 800; }
.bottom-recommend-price strong { color: #e5484d; }
.bottom-recommend-rating { color: var(--muted); }
.bottom-recommend-cta { display: flex; min-height: 42px; align-items: center; justify-content: center; margin-top: auto; padding: 0 10px; border: 1px solid #1769d2; border-radius: 9px; background: #1769d2; color: #fff; font-size: .76rem; font-weight: 900; text-align: center; transition: transform .18s ease, color .18s ease, background .18s ease; }
.bottom-recommend-card:hover .bottom-recommend-cta { transform: scale(1.02); background: #fff; color: #1769d2; }
.bottom-recommend-disclosure { margin: 12px 0 0; color: var(--muted); font-size: .68rem; line-height: 1.5; }
@media (max-width: 640px) {
  .bottom-recommend-widget { margin: 26px 12px 4px; padding: 18px 14px; border-radius: 14px; }
  .bottom-recommend-heading { margin-bottom: 14px; }
  .bottom-recommend-heading h2 { font-size: 1.08rem; }
  .bottom-recommend-grid { grid-template-columns: 1fr; gap: 12px; }
  .bottom-recommend-card { display: grid; grid-template-columns: minmax(112px, 36%) minmax(0, 1fr); }
  .bottom-recommend-media { padding: 10px 0 10px 10px; }
  .bottom-recommend-image,
  .bottom-recommend-image-placeholder { height: 100%; min-height: 138px; aspect-ratio: auto; }
  .bottom-recommend-shipping { top: 17px; left: 17px; }
  .bottom-recommend-body { padding: 12px; }
  .bottom-recommend-cta { min-height: 40px; padding: 6px 8px; font-size: .72rem; line-height: 1.3; }
}
.product-search-section { margin: 18px 0 22px; padding: 16px; border: 1px solid rgba(15,118,110,.22); border-radius: 12px; background: #f4faf8; }
.product-search-section[hidden] { display: none; }
.product-search-heading { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.product-search-heading h2, .article-results-heading { margin: 0; font-size: 1rem; }
.product-search-heading span { color: var(--muted); font-size: .78rem; }
.product-search-results { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(250px, 100%), 1fr)); gap: 10px; }
.product-search-card { display: flex; align-items: center; gap: 12px; min-width: 0; padding: 11px; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); color: var(--ink); text-decoration: none; }
.product-search-card:hover { border-color: var(--accent); text-decoration: none; }
.product-search-card img { width: 76px; height: 76px; flex: 0 0 76px; border-radius: 8px; object-fit: contain; background: #fff; }
.product-search-body { display: flex; flex-direction: column; gap: 3px; min-width: 0; font-size: .78rem; }
.product-search-body > strong { line-height: 1.4; word-break: keep-all; }
.product-search-type { color: var(--accent); font-size: .7rem; font-weight: 800; }
.product-search-price { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 7px; }
.product-search-price strong { color: #dc2626; }
.product-search-price del, .product-search-review { color: var(--muted); }
.product-search-disclosure { margin: 9px 0 0; color: var(--muted); font-size: .68rem; line-height: 1.45; }
.article-results-heading { margin: 20px 0 8px; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(300px, 100%), 1fr));
  gap: 16px;
  padding-top: 14px;
}
.card {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  contain: layout paint;
  content-visibility: auto;
  contain-intrinsic-size: 420px;
  transition: box-shadow .2s, transform .18s;
}
.card:hover { box-shadow: 0 6px 28px rgba(0,0,0,.09); transform: translateY(-3px); }
.card-body { padding: 14px 16px 16px; flex: 1; display: flex; flex-direction: column; }
.card h2 { margin: 0 0 8px; font-size: clamp(0.98rem, 2.8vw, 1.1rem); line-height: 1.38; word-break: keep-all; }
.card h2 a { color: var(--ink); }
.card h2 a:hover { color: var(--accent); text-decoration: none; }
.card-author { margin: -3px 0 8px; color: var(--muted); font-size: 0.78rem; line-height: 1.4; }
.card-excerpt { margin: 0 0 12px; font-size: 0.87rem; color: var(--muted); line-height: 1.55;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; flex: 1; }

/* ── card thumbnail ── */
.card-thumb { display: block; }
.card-img {
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  object-position: center center;
  border-radius: 0;
  display: block;
  margin: 0;
}

/* ── tags ── */
.tags { display: flex; flex-wrap: wrap; gap: 5px; }
.tag {
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 2px 8px;
  color: var(--muted);
  font-size: 0.75rem;
  white-space: nowrap;
}

/* ── post ── */
.post {
  max-width: 720px;
  margin: 0 auto;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: clamp(16px, 4vw, 32px);
}
.post h1 {
  margin: 8px 0 14px;
  font-size: clamp(1.4rem, 5vw, 2.4rem);
  line-height: 1.2;
  word-break: keep-all;
}
.movie-post { max-width: 920px; }
.movie-header {
  display: grid;
  grid-template-columns: minmax(190px, 280px) minmax(0, 1fr);
  align-items: start;
  gap: clamp(20px, 4vw, 38px);
  margin-bottom: 30px;
}
.movie-poster-wrap { overflow: hidden; border-radius: 16px; background: #101827; box-shadow: 0 14px 32px rgba(15, 23, 42, .22); }
.movie-poster { width: 100%; aspect-ratio: 2 / 3; object-fit: cover; }
.movie-heading { min-width: 0; }
.movie-heading h1 { margin-top: 4px; }
.movie-facts { display: grid; gap: 0; margin: 22px 0 0; border-top: 1px solid var(--line); }
.movie-facts > div { display: grid; grid-template-columns: 84px 1fr; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--line); }
.movie-facts dt { color: var(--muted); font-size: .84rem; font-weight: 700; }
.movie-facts dd { margin: 0; font-size: .9rem; }
.movie-section { margin-top: 32px; }
.movie-section h2 { margin: 0 0 12px; font-size: 1.3rem; }
.movie-review-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.movie-review-card { margin: 0; padding: 16px; border: 1px solid var(--line); border-radius: 12px; background: #f8fafc; }
.movie-review-card p { margin: 0 0 9px; font-size: .92rem; line-height: 1.65; }
.movie-review-card footer, .movie-review-note, .movie-image-credit { color: var(--muted); font-size: .75rem; }
.movie-spoiler { border: 1px solid #d8c8ad; border-radius: 12px; background: #fffaf0; }
.movie-spoiler summary { cursor: pointer; padding: 14px 16px; font-weight: 800; }
.movie-spoiler p { margin: 0; padding: 0 16px 16px; }
.movie-image-credit { margin-top: 22px; padding-top: 14px; border-top: 1px solid var(--line); }
.movie-fixture-notice { margin-bottom: 20px; padding: 12px 14px; border: 1px solid #f59e0b; border-radius: 10px; background: #fffbeb; color: #92400e; font-size: .85rem; font-weight: 700; }
.netflix-summary-box { display: grid; gap: 0; margin: 20px 0 0; border: 1px solid #cbd5e1; border-radius: 12px; background: #f8fafc; }
.netflix-summary-box > div { padding: 11px 13px; border-bottom: 1px solid #dbe3ec; }
.netflix-summary-box > div:last-child { border-bottom: 0; }
.netflix-summary-box dt { color: #475569; font-size: .76rem; font-weight: 800; }
.netflix-summary-box dd { margin: 3px 0 0; font-size: .9rem; line-height: 1.5; }
.netflix-star-rating { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin: 10px 0 16px; }
.netflix-star-rating strong { color: #334155; font-size: .92rem; font-variant-numeric: tabular-nums; }
.netflix-stars { position: relative; display: inline-block; color: #d6d9df; font-size: 1.35rem; line-height: 1; letter-spacing: 2px; }
.netflix-stars-base { display: block; }
.netflix-stars-fill { position: absolute; inset: 0 auto 0 0; overflow: hidden; width: 0; color: #f5b301; white-space: nowrap; }
.netflix-video-frame { overflow: hidden; width: 100%; aspect-ratio: 16 / 9; border-radius: 16px; background: #0f172a; box-shadow: 0 14px 30px rgba(15, 23, 42, .18); }
.netflix-video-frame iframe { display: block; width: 100%; height: 100%; border: 0; }
.netflix-character-list, .netflix-viewing-points { display: grid; gap: 9px; padding-left: 22px; }
.netflix-character-list li { display: grid; grid-template-columns: minmax(90px, 150px) 1fr; gap: 12px; }
.netflix-character-list span { color: var(--muted); }
.netflix-review-columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.netflix-review-columns section { padding: 16px; border: 1px solid var(--line); border-radius: 12px; background: #f8fafc; }
.netflix-review-columns h3 { margin: 0 0 8px; font-size: 1rem; }
.netflix-review-columns ul { margin: 0; padding-left: 20px; }
.netflix-review-columns li { margin: 5px 0; }
.review-card-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.review-card { position: relative; margin: 0; padding: 18px 18px 16px; border: 1px solid #dbe3ec; border-radius: 16px; background: #f8fafc; box-shadow: 0 8px 20px rgba(15, 23, 42, .06); }
.review-card::after { position: absolute; bottom: -8px; left: 28px; width: 14px; height: 14px; border-right: 1px solid #dbe3ec; border-bottom: 1px solid #dbe3ec; background: #f8fafc; content: ""; transform: rotate(45deg); }
.review-card p { margin: 0 0 12px; color: #334155; font-size: .94rem; line-height: 1.7; }
.review-card cite { color: #64748b; font-size: .76rem; font-style: normal; font-weight: 700; }
@media (max-width: 640px) {
  .movie-header { grid-template-columns: 1fr; }
  .movie-poster-wrap { width: min(78vw, 320px); margin: 0 auto; }
  .movie-review-grid { grid-template-columns: 1fr; }
  .netflix-character-list li, .netflix-review-columns, .review-card-grid { grid-template-columns: 1fr; }
  .netflix-video-frame { border-radius: 12px; }
  .netflix-post .product-recommendation-link { width: 100%; }
}
.back { display: inline-block; margin-bottom: 20px; color: var(--muted); font-size: 0.9rem; }
.source-box,
.reader-context,
.editorial-note,
.related-posts {
  margin-top: 28px;
  padding-top: 20px;
  border-top: 1px solid var(--line);
}
.source-box h2,
.reader-context h2,
.editorial-note h2,
.related-posts h2 {
  margin: 0 0 10px;
  font-size: 1.05rem;
  line-height: 1.35;
}
.source-box p,
.reader-context p,
.editorial-note p {
  margin: 0 0 10px;
  color: var(--muted);
  font-size: 0.9rem;
}
.source-box ul,
.reader-context ul,
.related-posts ul {
  margin: 0;
  padding-left: 1.15rem;
}
.source-box li,
.reader-context li,
.related-posts li {
  margin: 0 0 7px;
}
.reader-context {
  background: #f8fbf8;
  border: 1px solid rgba(15,118,110,.18);
  border-radius: 8px;
  padding: 16px 18px;
}
.reader-faq { display: grid; gap: 10px; margin: 0; }
.reader-faq > div { padding: 12px 14px; border-radius: 8px; background: #fff; }
.reader-faq dt { color: var(--ink); font-size: .92rem; font-weight: 800; }
.reader-faq dd { margin: 5px 0 0; color: var(--muted); font-size: .86rem; line-height: 1.6; }
.official-source-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.official-source-badge { display: inline-flex; align-items: center; gap: 8px; padding: 9px 12px; border: 1px solid rgba(15,118,110,.3); border-radius: 8px; background: #f4faf8; color: var(--ink); font-size: .86rem; font-weight: 650; }
.official-source-badge:hover { text-decoration: none; border-color: var(--accent); }
.official-source-badge span { padding: 2px 6px; border-radius: 999px; background: var(--accent); color: #fff; font-size: .68rem; }
.related-posts li span {
  display: block;
  color: var(--muted);
  font-size: 0.78rem;
}

/* ── search and tag pages ── */
.search-page {
  max-width: 920px;
  border-radius: 12px;
}
.search-hero {
  padding-bottom: 18px;
  border-bottom: 1px solid var(--line);
}
.search-hero h1 {
  margin-bottom: 8px;
}
.search-panel {
  margin-top: 18px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #faf8f1;
}
.search-panel input[type="search"] {
  width: 100%;
  height: 44px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
  color: var(--ink);
  font: inherit;
  padding: 0 14px;
  outline: none;
  -webkit-appearance: none;
}
.search-panel input[type="search"]:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px rgba(15,118,110,.12);
}
.suggestions {
  min-height: 22px;
  margin-top: 8px;
  color: var(--muted);
  font-size: 0.85rem;
}
.search-meta {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  margin-top: 12px;
}
.category-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.chip {
  min-height: 32px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--paper);
  color: var(--muted);
  padding: 0 12px;
  cursor: pointer;
  font: inherit;
  font-size: 0.85rem;
}
.chip:hover,
.chip.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.sort-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  font-size: 0.85rem;
  white-space: nowrap;
}
.sort-label select {
  height: 32px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
  color: var(--ink);
  padding: 0 8px;
}
.tag-overview {
  margin-top: 18px;
  padding: 18px;
  border: 1px solid rgba(15,118,110,.22);
  border-radius: 12px;
  background: linear-gradient(135deg, #f2fbf8 0%, #fffdf8 58%, #f7f1df 100%);
}
.tag-overview-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  color: var(--ink);
}
.tag-count {
  color: var(--accent);
  font-size: 2.2rem;
  font-weight: 800;
  line-height: 1;
}
.tag-overview-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 12px;
}
.tag-overview-meta span {
  border: 1px solid rgba(15,118,110,.2);
  border-radius: 999px;
  background: rgba(255,255,255,.66);
  color: #33524d;
  padding: 3px 9px;
  font-size: 0.8rem;
}
.related-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 14px;
}
.related-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: var(--paper);
}
.related-tag small {
  color: var(--accent);
  font-size: 0.68rem;
}
.muted-text {
  color: var(--muted);
  font-size: 0.86rem;
}
.results-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin: 18px 0 10px;
  color: var(--muted);
  font-size: 0.9rem;
}
.results-summary strong {
  color: var(--ink);
}
.search-results {
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
}
.search-result {
  border-radius: 10px;
  padding: 16px;
}
.search-result h2 {
  margin-top: 10px;
}
.result-topline {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--muted);
  font-size: 0.82rem;
}
.no-results {
  border: 1px dashed var(--line);
  border-radius: 10px;
  padding: 24px;
  text-align: center;
  color: var(--muted);
  background: #faf8f1;
}
.suggestion-text {
  margin-bottom: 0;
  font-size: 0.9rem;
}

/* ── cover image ── */
.cover {
  display: block;
  margin: 0 auto 20px;
  width: 100%;
  max-width: 720px;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  object-position: center center;
  border-radius: 8px;
  background: #ece7da;
}

/* ── post content ── */
.content { margin-top: 24px; }
.content h2 { margin-top: 28px; font-size: clamp(1.1rem, 3.5vw, 1.4rem); line-height: 1.3; word-break: keep-all; }
.content h3 { font-size: clamp(1rem, 3vw, 1.2rem); }
.content p { margin: 0 0 1em; }
.content ul, .content ol { padding-left: 1.4em; }
.content li { margin-bottom: 0.3em; }
.content ul, .movie-section ul, .key-facts ul { list-style: none; padding-left: 0; }
.content ul > li, .movie-section ul > li, .key-facts ul > li { position: relative; padding-left: 1.55rem; }
.content ul > li::before, .movie-section ul > li::before, .key-facts ul > li::before { content: "✓"; position: absolute; left: 0; top: 0; color: #0050ff; font-weight: 900; }

/* ── table: scrollable on mobile ── */
.content .table-wrap { overflow-x: auto; -webkit-overflow-scrolling: touch; margin: 16px 0; }
.content > blockquote,
.movie-section blockquote,
#executive-summary > blockquote { margin: 12px 0 22px; padding: 14px 16px; border: 1px solid #d9dee8; border-left: 5px solid #0050ff; border-radius: 8px; background: #f5f7fa; }
.content > blockquote p,
#executive-summary > blockquote p { margin: 0 0 6px; }
.content > blockquote p:last-child,
#executive-summary > blockquote p:last-child { margin-bottom: 0; }
#executive-summary { margin: 24px 0; }
#executive-summary > h2 { margin-bottom: 8px; }
.key-facts { margin: 22px 0; padding: 16px 18px; border: 1px solid #d7e5e1; border-radius: 10px; background: #fbfdfc; }
.key-facts h2 { margin-top: 0; }
.key-facts ul { margin: 0; padding-left: 1.25rem; }
.key-facts li + li { margin-top: 6px; }
.bid-card-grid { display: grid; gap: 12px; margin: 16px 0 24px; }
.bid-card { padding: 16px; border: 1px solid var(--line); border-radius: 10px; background: #fff; }
.bid-card-title { display: flex; align-items: flex-start; gap: 9px; margin-bottom: 12px; }
.bid-card-title h3 { margin: 0; font-size: 1rem; line-height: 1.45; }
.bid-type { flex: none; padding: 3px 7px; border-radius: 999px; background: #e8f4f1; color: var(--accent); font-size: .7rem; font-weight: 800; }
.bid-card dl { display: grid; grid-template-columns: 1.1fr .9fr 1.2fr 1fr; gap: 0; margin: 0; border-top: 1px solid var(--line); }
.bid-card dl > div { min-width: 0; padding: 10px 10px 0 0; }
.bid-card dt { color: var(--muted); font-size: .72rem; }
.bid-card dd { margin: 4px 0 0; overflow-wrap: anywhere; font-size: .82rem; }
.deadline-badge { display: inline-flex; margin-left: 5px; padding: 2px 7px; border-radius: 999px; background: #fff1cf; color: #8a5200; font-size: .7rem; font-weight: 800; white-space: nowrap; }
.deadline-badge.is-today { background: #fee2e2; color: #b91c1c; }
.deadline-badge.is-closed { background: #ececec; color: #666; }

/* center images inside post content */
.content img { display: block; margin: 16px auto; width: 100%; max-width: 100%; height: auto; aspect-ratio: 16 / 9; object-fit: cover; background: #ece7da; }
.content table { width: 100%; min-width: 360px; border-collapse: collapse; font-size: 0.9rem; }
.content th, .content td { border: 1px solid var(--line); padding: 8px 10px; text-align: left; white-space: nowrap; }
.content th { background: #ece7da; }

/* ── featured product ── */
.product-rotation { margin: 28px 0 0; }
.product-bridge-copy {
  margin: 0 0 10px;
  padding: 13px 15px;
  border-left: 4px solid #3182f6;
  border-radius: 8px;
  background: #edf6ff;
  color: #174f91;
  font-size: .88rem;
  line-height: 1.65;
}
.product-bridge-copy strong,
.product-bridge-copy span { display: block; }
.product-bridge-copy strong { margin-bottom: 3px; color: #0b57b7; font-size: .96rem; }
.product-recommendation {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin: 0;
  padding: 18px;
  border: 1px solid rgba(49,130,246,.28);
  border-radius: 18px;
  background: #f7fbff;
  box-shadow: 0 14px 34px rgba(15,23,42,.14);
}
.product-recommendation-image-link {
  display: block;
  width: 100%;
  max-height: 340px;
  aspect-ratio: 1 / 1;
  overflow: hidden;
  border-radius: 9px;
  background: #fff;
}
.product-recommendation-image {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.product-recommendation-body { min-width: 0; }
.product-recommendation-label {
  margin: 0 0 5px;
  color: #e5484d;
  font-size: 0.78rem;
  font-weight: 800;
  letter-spacing: .04em;
}
.product-benefit-badges { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 10px; }
.product-benefit-badges span { display: inline-flex; padding: 5px 9px; border: 1px solid rgba(49,130,246,.32); border-radius: 999px; background: #e8f3ff; color: #1261c9; font-size: .72rem; font-weight: 800; }
.product-recommendation-name {
  margin: 0 0 8px;
  color: var(--ink);
  font-size: 1.05rem;
  font-weight: 700;
  line-height: 1.45;
}
.product-recommendation-price {
  display: flex;
  gap: 7px;
  align-items: baseline;
  margin: 0 0 8px;
  font-size: .9rem;
}
.product-recommendation-price strong { color: #dc2626; }
.product-recommendation-price del { color: var(--muted); font-size: .8rem; }
.product-recommendation-price span { color: var(--ink); font-weight: 800; }
.product-trust-card { margin: 0 0 9px; padding: 9px 11px; border: 1px solid #f4d78b; border-radius: 8px; background: #fff9e8; color: #9a5b00; font-size: .82rem; font-weight: 800; }
.product-recommendation-reason {
  margin: 0 0 6px;
  color: var(--accent);
  font-size: .86rem;
  font-weight: 650;
  line-height: 1.5;
}
.product-recommendation-description,
.product-recommendation-guide {
  margin: 0 0 7px;
  color: var(--muted);
  font-size: .84rem;
  line-height: 1.55;
}
.product-recommendation-guide { margin-bottom: 13px; color: var(--ink); }
.toss-cta-button,
.product-recommendation-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 48px;
  width: 100%;
  padding: 10px 16px;
  border-radius: 8px;
  box-sizing: border-box;
  border: 2px solid #0050ff;
  background: #0050ff;
  box-shadow: 0 9px 22px rgba(0,80,255,.3);
  color: #fff;
  font-size: .9rem;
  font-weight: 800;
  transition: transform .16s ease, filter .16s ease, box-shadow .16s ease;
}
.product-recommendation-link span { margin-left: 5px; transition: transform .18s; }
.product-recommendation-link:hover span { transform: translateX(3px); }
.toss-cta-button:hover,
.product-recommendation-link:hover { color: #fff; text-decoration: none; filter: brightness(1.08); transform: translateY(-1px); }
.toss-cta-button:active,
.product-recommendation-link:active { transform: scale(.98); box-shadow: 0 4px 12px rgba(0,80,255,.28); }
.product-recommendation-disclosure {
  margin: 11px 0 0;
  color: var(--muted);
  font-size: .75rem;
  line-height: 1.55;
}
.product-user-reviews {
  margin: 16px 0 0;
  padding: 14px;
  border: 1px solid rgba(15,118,110,.16);
  border-radius: 8px;
  background: #fff;
}
.product-user-reviews-title { margin: 0; color: var(--ink); font-size: .9rem; font-weight: 800; }
.product-user-reviews-summary { margin: 3px 0 9px; color: var(--accent); font-size: .8rem; font-weight: 700; }
.product-user-reviews ul { margin: 0; padding: 0; list-style: none; }
.product-user-review { position: relative; margin: 8px 0 0; padding: 10px 12px; border: 1px solid #f1dfb5; border-radius: 10px; background: #fffaf0; font-size: .8rem; line-height: 1.55; }
.product-user-review::after { content: ""; position: absolute; left: 18px; bottom: -7px; width: 12px; height: 12px; border-right: 1px solid #f1dfb5; border-bottom: 1px solid #f1dfb5; background: #fffaf0; transform: rotate(45deg); }
.product-user-review-rating { display: block; margin: 0 0 4px; color: #b45309; font-weight: 800; }
.product-user-review q { color: var(--ink); }
.product-user-review-author { display: block; margin: 6px 0 0; color: var(--muted); font-size: .74rem; }
.product-user-reviews-more { display: inline-block; margin-top: 7px; font-size: .78rem; font-weight: 700; }
.product-user-reviews-note,
.product-user-reviews-empty { margin: 8px 0 0; color: var(--muted); font-size: .72rem; line-height: 1.5; }

/* ── ad slot ── */
.ad-slot {
  display: block;
  min-height: 112px;
  margin: 20px 0;
  overflow: hidden;
  border-radius: 8px;
  background: rgba(222,216,202,.22);
}
.ad-label {
  padding: 6px 10px 0;
  color: var(--muted);
  font-size: 0.72rem;
  line-height: 1;
  text-align: center;
}
.ad-slot:empty { display: none; }

/* ── dashboard ── */
.empty { padding: 24px 0; color: var(--muted); }
.stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin: 20px 0; }
.stats div { border: 1px solid var(--line); border-radius: 8px; padding: 14px; background: #faf7ef; }
.stats strong { display: block; font-size: 1.8rem; line-height: 1.1; }
.stats span { color: var(--muted); font-size: 0.85rem; }

/* ── mobile ── */
@media (max-width: 480px) {
  main { width: 100%; padding: 0 0 48px; }
  .site-header .page-shell { padding: 10px 16px 0; }
  .header-top { flex-wrap: wrap; gap: 8px; padding-bottom: 8px; }
  .header-search { order: 3; flex: none; width: 100%; max-width: 100%; height: 38px; }
  .header-search input[type="search"] { height: 38px; }
  .search-btn { height: 38px; }
  .language-switcher { margin-left: auto; height: 34px; }
  .language-switcher select { width: 104px; height: 34px; font-size: 0.78rem; }
  .site-nav { padding: 0 4px; }
  .hero { padding: 10px 16px 8px; }
  .home-notices { padding: 12px; }
  .home-notice-grid { grid-template-columns: 1fr; }
  .home-products { padding: 12px 12px 10px; }
  .home-product-strip {
    grid-template-columns: none;
    grid-auto-flow: column;
    grid-auto-columns: minmax(230px, 82vw);
    overflow-x: auto;
    scroll-snap-type: x mandatory;
    scrollbar-width: thin;
    overscroll-behavior-inline: contain;
  }
  .grid { grid-template-columns: 1fr; gap: 10px; padding: 10px 12px 0; }
  .card { border-radius: 10px; contain-intrinsic-size: 390px; }
  .card-body { padding: 12px 14px 14px; }
	  .product-recommendation { gap: 12px; padding: 14px; border-radius: 16px; }
	  .product-recommendation-image-link { height: min(72vw, 300px); }
	  .toss-cta-button, .product-recommendation-link { display: flex; width: 100%; min-height: 52px; padding-inline: 12px; text-align: center; }
	  .post { border-radius: 0; border-left: none; border-right: none; padding: 16px; }
	  .bid-card dl { grid-template-columns: 1fr; }
	  .bid-card dl > div { display: grid; grid-template-columns: 76px 1fr; gap: 8px; padding: 9px 0; border-top: 1px dashed var(--line); }
	  .bid-card dl > div:first-child { border-top: 0; }
	  .bid-card dd { margin: 0; }
	  .search-page { max-width: none; }
	  .search-panel { padding: 14px; }
	  .search-meta { flex-direction: column; align-items: stretch; }
	  .category-filters { width: 100%; }
	  .sort-label { justify-content: space-between; width: 100%; }
	  .sort-label select { max-width: 150px; }
	  .tag-overview { padding: 16px; }
	  .results-summary { align-items: flex-start; flex-direction: column; gap: 4px; }
	  .cover { border-radius: 0; aspect-ratio: 16 / 9; object-fit: cover; object-position: center center; max-height: 200px; }
  .ad-slot { min-height: 96px; margin: 16px 0; border-radius: 6px; }
  .content table { font-size: 0.82rem; }
  .content th, .content td { padding: 6px 8px; }
  .stats { grid-template-columns: 1fr; }
}

@media (min-width: 481px) and (max-width: 768px) {
  .cover { max-height: 280px; }
}
"""
        extra = (
            "\n.pagination { display:flex; justify-content:center; align-items:center; gap:4px; margin-top:32px; margin-bottom:8px; flex-wrap:nowrap; overflow-x:auto; -webkit-overflow-scrolling:touch; padding:4px 12px 8px; scrollbar-width:none; }"
            " .pagination::-webkit-scrollbar { display:none; }"
            " .pagination a,.pagination button,.pagination .current { min-width:34px; height:34px; display:inline-flex; align-items:center; justify-content:center; border-radius:8px; font-size:0.875rem; flex-shrink:0; }"
            " .pagination a,.pagination button { color:var(--accent); border:1px solid var(--line); background:var(--paper); text-decoration:none; transition:background .15s,color .15s; cursor:pointer; font:inherit; }"
            " .pagination a:hover,.pagination button:hover { background:var(--accent); color:#fff; border-color:var(--accent); }"
            " .pagination .current { background:var(--accent); color:#fff; font-weight:700; border:1px solid var(--accent); }"
            " .pagination .prev,.pagination .next { padding:0 10px; min-width:auto; font-size:0.8rem; border-radius:8px; white-space:nowrap; }"
            " .pagination .pages { display:contents; }"
        )
        (self.public_dir / "style.css").write_text((css.strip() + "\n" + extra).lstrip() + "\n", encoding="utf-8")

    def _write_robots(self) -> None:
        crawl_rules = (
            "Allow: /\n"
            "Disallow: /page/\n"
            "Disallow: /page*.html\n"
            "Disallow: /search.html\n"
            "Disallow: /category/\n"
            "Disallow: /*?*tag=\n"
            "Disallow: /*?*category=\n"
        )
        ai_crawlers = (
            "GPTBot",
            "ChatGPT-User",
            "Google-Extended",
            "Claude-Web",
            "ClaudeBot",
            "PerplexityBot",
            "OmgiliBot",
            "CCBot",
        )
        groups = [f"User-agent: {crawler}\n{crawl_rules}" for crawler in ai_crawlers]
        groups.append(f"User-agent: *\n{crawl_rules}")
        content = "\n".join(groups) + (
            f"\nSitemap: {self.site_url}/sitemap-static.xml\n"
            f"Sitemap: {self.site_url}/sitemap.xml\n"
            f"Sitemap: {self.site_url}/sitemap-index.xml\n"
        )
        (self.public_dir / "robots.txt").write_text(content, encoding="utf-8")

    def _write_favicon(self) -> None:
        svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <rect width="32" height="32" rx="7" fill="#0f766e"/>
  <rect x="6" y="7" width="20" height="2.8" rx="1.4" fill="white" opacity="0.92"/>
  <rect x="6" y="13" width="13" height="2.8" rx="1.4" fill="white" opacity="0.92"/>
  <path d="M6 22.5 Q9.5 18 13 22.5 Q16.5 27 20 22.5 Q23.5 18 26 22.5" stroke="white" stroke-width="2.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""
        (self.public_dir / "favicon.svg").write_text(svg, encoding="utf-8")
        for size, name in (
            (48, "favicon-48x48.png"),
            (180, "apple-touch-icon.png"),
            (192, "icon-192x192.png"),
            (512, "favicon-512x512.png"),
        ):
            (self.public_dir / name).write_bytes(self._brand_png(size))
        (self.public_dir / "og-default.png").write_bytes(self._default_social_png())
        manifest = {
            "name": self.site_title,
            "short_name": self.site_title,
            "icons": [
                {"src": "./icon-192x192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "./favicon-512x512.png", "sizes": "512x512", "type": "image/png"},
            ],
            "theme_color": "#0f766e",
            "background_color": "#0f766e",
            "display": "standalone",
        }
        (self.public_dir / "site.webmanifest").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _brand_png(size: int) -> bytes:
        teal = (15, 118, 110, 255)
        white = (255, 255, 255, 238)
        transparent = (0, 0, 0, 0)
        radius = max(7, size // 5)
        pixels: list[list[tuple[int, int, int, int]]] = []

        def inside_round_rect(x: int, y: int, w: int, h: int, r: int) -> bool:
            if r <= x < w - r or r <= y < h - r:
                return 0 <= x < w and 0 <= y < h
            cx = r if x < r else w - r - 1
            cy = r if y < r else h - r - 1
            return (x - cx) ** 2 + (y - cy) ** 2 <= r ** 2

        for y in range(size):
            row = []
            for x in range(size):
                row.append(teal if inside_round_rect(x, y, size, size, radius) else transparent)
            pixels.append(row)

        def fill_rect(x0: int, y0: int, w: int, h: int, color: tuple[int, int, int, int]) -> None:
            rr = max(1, h // 2)
            for yy in range(y0, y0 + h):
                for xx in range(x0, x0 + w):
                    if 0 <= xx < size and 0 <= yy < size and inside_round_rect(xx - x0, yy - y0, w, h, rr):
                        pixels[yy][xx] = color

        def draw_disc(cx: int, cy: int, r: int, color: tuple[int, int, int, int]) -> None:
            for yy in range(cy - r, cy + r + 1):
                for xx in range(cx - r, cx + r + 1):
                    if 0 <= xx < size and 0 <= yy < size and (xx - cx) ** 2 + (yy - cy) ** 2 <= r ** 2:
                        pixels[yy][xx] = color

        def draw_line(x1: int, y1: int, x2: int, y2: int, width: int, color: tuple[int, int, int, int]) -> None:
            steps = max(abs(x2 - x1), abs(y2 - y1), 1)
            for step in range(steps + 1):
                t = step / steps
                x = round(x1 + (x2 - x1) * t)
                y = round(y1 + (y2 - y1) * t)
                draw_disc(x, y, max(1, width // 2), color)

        fill_rect(size * 6 // 32, size * 7 // 32, size * 20 // 32, max(3, size * 3 // 32), white)
        fill_rect(size * 6 // 32, size * 13 // 32, size * 13 // 32, max(3, size * 3 // 32), white)
        points = [
            (size * 6 // 32, size * 23 // 32),
            (size * 10 // 32, size * 19 // 32),
            (size * 14 // 32, size * 23 // 32),
            (size * 18 // 32, size * 27 // 32),
            (size * 22 // 32, size * 23 // 32),
            (size * 26 // 32, size * 23 // 32),
        ]
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            draw_line(x1, y1, x2, y2, max(3, size * 3 // 32), white)

        raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in pixels)
        def chunk(kind: bytes, data: bytes) -> bytes:
            import binascii
            payload = kind + data
            return struct.pack(">I", len(data)) + payload + struct.pack(">I", binascii.crc32(payload) & 0xFFFFFFFF)

        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b"")
        )

    def _default_social_png(self) -> bytes:
        width, height = 1200, 630
        bg = (247, 245, 239, 255)
        teal = (15, 118, 110, 255)
        ink = (35, 35, 35, 255)
        muted = (222, 216, 202, 255)
        pixels = [[bg for _ in range(width)] for _ in range(height)]

        def fill_rect(x0: int, y0: int, w: int, h: int, color: tuple[int, int, int, int]) -> None:
            for yy in range(max(0, y0), min(height, y0 + h)):
                for xx in range(max(0, x0), min(width, x0 + w)):
                    pixels[yy][xx] = color

        def draw_line(x1: int, y1: int, x2: int, y2: int, line_width: int, color: tuple[int, int, int, int]) -> None:
            steps = max(abs(x2 - x1), abs(y2 - y1), 1)
            radius = max(1, line_width // 2)
            for step in range(steps + 1):
                t = step / steps
                x = round(x1 + (x2 - x1) * t)
                y = round(y1 + (y2 - y1) * t)
                for yy in range(y - radius, y + radius + 1):
                    for xx in range(x - radius, x + radius + 1):
                        if 0 <= xx < width and 0 <= yy < height and (xx - x) ** 2 + (yy - y) ** 2 <= radius ** 2:
                            pixels[yy][xx] = color

        fill_rect(0, 0, width, 18, teal)
        fill_rect(86, 96, 156, 156, teal)
        # Reuse the simple icon shape by drawing its recognizable white marks at larger scale.
        fill_rect(116, 132, 96, 14, (255, 255, 255, 238))
        fill_rect(116, 162, 64, 14, (255, 255, 255, 238))
        draw_line(116, 212, 136, 194, 11, (255, 255, 255, 238))
        draw_line(136, 194, 156, 212, 11, (255, 255, 255, 238))
        draw_line(156, 212, 176, 230, 11, (255, 255, 255, 238))
        draw_line(176, 230, 196, 212, 11, (255, 255, 255, 238))
        draw_line(196, 212, 222, 212, 11, (255, 255, 255, 238))

        # Pixel-style title bars. They intentionally avoid readable text inside the PNG;
        # crawlers only need a stable 1200x630 image, while HTML carries the text.
        fill_rect(286, 116, 420, 34, ink)
        fill_rect(286, 174, 610, 24, teal)
        fill_rect(86, 354, 820, 18, muted)
        fill_rect(86, 402, 680, 18, muted)
        fill_rect(86, 450, 760, 18, muted)
        fill_rect(86, 522, 230, 16, teal)
        fill_rect(344, 522, 230, 16, muted)
        fill_rect(602, 522, 230, 16, muted)

        raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in pixels)

        def chunk(kind: bytes, data: bytes) -> bytes:
            import binascii
            payload = kind + data
            return struct.pack(">I", len(data)) + payload + struct.pack(">I", binascii.crc32(payload) & 0xFFFFFFFF)

        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b"")
        )

    def _news_article_schema(self, post: Post) -> dict:
        image_url = self._absolute_url(post.cover_image or "og-default.png")
        page_url = self._page_url(f"{post.slug}.html")
        display_author = self._display_author(post)
        return {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "mainEntityOfPage": {"@type": "WebPage", "@id": page_url},
            "headline": post.title,
            "description": post.excerpt,
            "image": [image_url],
            "datePublished": post.date.isoformat(),
            "dateModified": post.date.isoformat(),
            "articleSection": post.category,
            "keywords": ", ".join(post.tags),
            "inLanguage": "ko-KR",
            "author": {"@type": "Organization", "name": display_author},
            "publisher": {
                "@type": "Organization",
                "name": self.site_title,
                "logo": {
                    "@type": "ImageObject",
                    "url": f"{self.site_url}/favicon-512x512.png",
                    "width": 512,
                    "height": 512,
                },
            },
        }

    def _article_meta_tags(self, post: Post) -> str:
        tags = "\n".join(
            f'  <meta property="article:tag" content="{html.escape(tag)}">'
            for tag in post.tags[:12]
        )
        return (
            f'  <meta property="article:published_time" content="{html.escape(post.date.isoformat())}">\n'
            f'  <meta property="article:modified_time" content="{html.escape(post.date.isoformat())}">\n'
            f'  <meta property="article:section" content="{html.escape(post.category)}">\n'
            f"{tags}"
        )

    def _write_cname(self) -> None:
      if self.custom_domain:
        (self.public_dir / "CNAME").write_text(self.custom_domain.strip() + "\n", encoding="utf-8")

      # write ads.txt so AdSense crawler can find publisher info at site root
      pub = (self.adsense_publisher_id or "ca-pub-3870943054399059").strip()
      ads_pub = pub.removeprefix("ca-")
      ads_content = f"google.com, {ads_pub}, DIRECT, f08c47fec0942fa0\n"
      (self.public_dir / "ads.txt").write_text(ads_content, encoding="utf-8")

      # ensure search.json is present even if no posts
      if not (self.public_dir / "search.json").exists():
        (self.public_dir / "search.json").write_text("[]", encoding="utf-8")

    def _copy_assets(self) -> None:
        assets_dir = self.posts_dir.parent / "assets"
        if not assets_dir.exists():
            return
        target_dir = self.public_dir / "assets"
        target_dir.mkdir(parents=True, exist_ok=True)
        for path in assets_dir.rglob("*"):
            if path.is_file():
                dest = target_dir / path.relative_to(assets_dir)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)

    @staticmethod
    def _parse_date(value: str) -> datetime:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return datetime.now()

    @staticmethod
    def _excerpt(markdown_text: str) -> str:
        text = re.sub(r"```.*?```", "", markdown_text, flags=re.S)
        text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
        text = re.sub(r"[\n#>*_|`-]+", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:160] + ("..." if len(text) > 160 else "")

    @staticmethod
    def _tag_html(tags: list[str], prefix: str = "./") -> str:
        return "".join(f'<a class="tag" href="{prefix}search.html?tag={quote(tag)}">{html.escape(tag)}</a>' for tag in tags)
