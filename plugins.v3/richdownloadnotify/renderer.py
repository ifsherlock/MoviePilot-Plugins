"""下载通知模板与 Telegram HTML 的共同渲染入口。"""

import ast
import re
from functools import lru_cache
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import TemplateError, nodes
from jinja2.sandbox import ImmutableSandboxedEnvironment

MAX_TEMPLATE = 12000
MAX_HTML_BYTES = 24000
DEFAULT_RICH = Path(__file__).with_name("download.jinja").read_text(encoding="utf-8").strip()
DEFAULT_PLAIN = Path(__file__).with_name("download.plain.jinja").read_text(encoding="utf-8").strip()
VARIABLES = {
    "title_year": "影视标题与年份", "download_episodes": "本次下载集数", "season_fmt": "季号",
    "season_episode": "种子季集号", "site_name": "站点", "size": "大小", "freedate": "免费时间",
    "seeders": "做种数", "volume_factor": "促销", "hit_and_run": "Hit&Run", "resource_term": "质量",
    "pubdate": "发布时间", "labels": "标签", "torrent_title": "种子标题", "page_url": "种子详情链接",
    "description": "描述", "title": "影视标题", "year": "年份", "type": "媒体类型",
    "media_link": "媒体资料页（富消息）", "category": "类别", "webSource": "片源平台", "original_name": "原始名称",
    "current_time": "当前时间", "username": "下载用户",
    "track_number": "音轨序号", "artist": "艺术家", "album": "专辑", "audio_specs": "音质",
}
SAMPLE_TIME = "20:24"
_MOVIE = {
    "title": "示例电影", "title_year": "示例电影 (2024)", "year": "2024", "type": "电影",
    "category": "电影", "tmdbid": 597,
    "site_name": "示例站点", "size": "42.5G", "freedate": "2天23小时59分钟", "seeders": 128,
    "volume_factor": "50%", "hit_and_run": "否", "resource_term": "UHD BluRay REMUX HDR 2160p",
    "pubdate": "2026-12-06 20:25:10", "labels": "示例 中字 HDR10",
    "torrent_title": "Sample.Movie.2024.2160p.UHD.BluRay.REMUX.HEVC.HDR.DTS-HD.MA.5.1",
    "page_url": "https://example.com/torrent/movie",
    "description": "示例电影 / Sample Movie【4K原盘REMUX / 双语字幕示例】",
    "current_time": "2026-12-06 20:24:00",
}
_TV = {
    "title": "示例剧集", "title_year": "示例剧集 (2024)", "type": "电视剧", "category": "剧集", "tmdbid": 2316,
    "download_episodes": "E01-E12", "season_fmt": "S01", "season_episode": "S01E01-E12",
    "size": "36.8G", "seeders": 96, "resource_term": "BluRay 1080p", "labels": "示例 中字 完结",
    "original_name": "Sample.Series.S01.2024.1080p.BluRay.10bit.HEVC.FLAC.2.0",
    "torrent_title": "Sample.Series.2024.S01.1080p.BluRay.HEVC.FLAC",
    "page_url": "https://example.com/torrent/tv", "description": "示例剧集 / Sample Series【全12集 / 1080p双语字幕示例】",
}


def sample_context(sample: str) -> dict:
    return {**_MOVIE, **(_TV if sample == "tv" else {})}


def _media_link(context: dict) -> str:
    tmdb_kind = "movie" if context.get("type") == "电影" else "tv"
    for key, prefix in (
        ("tmdbid", f"https://www.themoviedb.org/{tmdb_kind}"),
        ("doubanid", "https://movie.douban.com/subject"),
        ("bangumiid", "https://bgm.tv/subject"),
        ("anilistid", "https://anilist.co/anime"),
    ):
        value = str(context.get(key)).strip()
        if value.isascii() and value.isdecimal() and value.strip("0"):
            return f"{prefix}/{value}"
    return ""


def http_url(value: object) -> str:
    if not isinstance(value, str) or not value.startswith(("http://", "https://")):
        return ""
    if any(ord(char) < 33 or char in "\\<>" for char in value):
        return ""
    try:
        url = urlsplit(value)
        return value if url.hostname and not url.username and not url.password else ""
    except ValueError:
        return ""


class _Environment(ImmutableSandboxedEnvironment):
    def is_safe_attribute(self, obj, attr, value):
        return type(obj) is str and attr in {"startswith", "endswith"}


def _environment(autoescape: bool) -> _Environment:
    env = _Environment(autoescape=autoescape)
    env.globals.clear()
    allowed_filters = {"e", "escape", "default", "length", "lower", "upper", "trim"}
    env.filters = {name: env.filters[name] for name in allowed_filters}
    return env


_RICH_ENV = _environment(True)
_PLAIN_ENV = _environment(False)
_ALLOWED_NODES = {
    nodes.Output, nodes.TemplateData, nodes.Name, nodes.Const, nodes.Filter, nodes.If,
    nodes.Or, nodes.And, nodes.Not, nodes.Compare, nodes.Operand, nodes.Test,
    nodes.Call, nodes.Getattr, nodes.Tuple, nodes.List, nodes.CondExpr,
}


@lru_cache(maxsize=32)
def _compile(source: str, rich: bool):
    env = _RICH_ENV if rich else _PLAIN_ENV
    tree = env.parse(source)
    for node in tree.find_all(nodes.Node):
        if type(node) not in _ALLOWED_NODES:
            raise ValueError("模板仅支持变量、条件判断和常用过滤器")
        if isinstance(node, nodes.Getattr) and node.attr not in {"startswith", "endswith"}:
            raise ValueError("仅允许字符串的 startswith 和 endswith 方法")
        if isinstance(node, nodes.Call) and not isinstance(node.node, nodes.Getattr):
            raise ValueError("模板不支持调用函数")
    return env.from_string(source)


def _render(source: str, context: dict, *, rich: bool) -> str:
    if len(source) > MAX_TEMPLATE:
        raise ValueError("模板过长")
    # 只传标量，避免模板访问下载上下文中的对象或账号配置。
    scalar_context = {
        key: value if type(value) in (str, int, float, bool) else None
        for key, value in context.items() if not key.startswith("_")
    }
    try:
        output = _compile(source, rich).render(scalar_context).strip()
    except (TemplateError, TypeError, RecursionError) as error:
        raise ValueError(f"模板语法错误：{error}") from error
    if len(output.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("渲染后的通知超过长度上限")
    return output


_TAGS = {
    "a", "b", "blockquote", "br", "caption", "code", "del", "em", "footer", "h1", "h2", "h3", "hr",
    "i", "li", "ol", "p", "pre", "s", "span", "strong", "table", "td", "tg-spoiler", "th", "tr", "u", "ul",
}
_VOID = {"br", "hr"}
_TABLE_FLAGS = {"bordered", "striped", "compact"}
_CELL_VALUES = {"align": {"left", "center", "right"}, "valign": {"top", "middle", "bottom"}}


def _attributes(tag: str, attrs: list) -> list[str]:
    result = []
    seen = set()
    for name, value in attrs:
        if name in seen:
            raise ValueError(f"<{tag}> 中的 {name} 重复")
        seen.add(name)
        valid = False
        if tag == "table" and name in _TABLE_FLAGS and value in (None, ""):
            result.append(name)
            continue
        if tag == "a" and name == "href":
            valid = bool(http_url(value))
        elif tag in {"td", "th"} and name in _CELL_VALUES:
            valid = value in _CELL_VALUES[name]
        elif tag in {"td", "th"} and name in {"colspan", "rowspan"}:
            valid = bool(re.fullmatch(r"[1-9][0-9]?", value or ""))
        elif tag == "span" and name == "class":
            valid = value == "tg-spoiler"
        if not valid:
            raise ValueError(f"<{tag}> 中的 {name} 属性或值不受支持")
        result.append(f'{name}="{escape(value, quote=True)}"')
    return result


class _Markup(HTMLParser):
    """以允许的标签与属性重新输出 HTML，预览和发送使用同一份结果。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in _TAGS:
            raise ValueError(f"不支持 <{tag}> 标签")
        if len(self.stack) >= 30:
            raise ValueError("HTML 标签嵌套过深")
        attributes = "".join(f" {attr}" for attr in _attributes(tag, attrs))
        if tag in _VOID:
            self.parts.append(f"<{tag}{attributes}/>")
        else:
            self.stack.append(tag)
            self.parts.append(f"<{tag}{attributes}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            raise ValueError(f"结束标签 </{tag}> 不匹配")
        self.stack.pop()
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        self.parts.append(escape(data, quote=False))

    def handle_decl(self, decl):
        raise ValueError("模板不支持 HTML 文档声明")

    def unknown_decl(self, data):
        raise ValueError("模板不支持 HTML 文档声明")


def render_rich(source: str, context: dict) -> str:
    output = _render(source, {**context, "media_link": _media_link(context)}, rich=True)
    if not output:
        raise ValueError("富消息正文为空")
    parser = _Markup()
    parser.feed(output)
    parser.close()
    if parser.stack:
        raise ValueError(f"缺少结束标签 </{parser.stack[-1]}>")
    rendered = "".join(parser.parts)
    # Telegram 的表格语法要求表格含有效单元格。条件全部为假时去掉空表。
    rendered = re.sub(r"<table(?:\s[^>]*)?>\s*</table>", "", rendered)
    if not rendered.strip() or len(rendered.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("富消息正文为空或超过长度上限")
    return rendered


def plain_fields(source: str) -> dict:
    if len(source) > MAX_TEMPLATE:
        raise ValueError("模板过长")
    try:
        fields = ast.literal_eval(source)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ValueError("普通模板需要使用包含 title 和 text 的字典") from error
    if not isinstance(fields, dict) or not any(key in fields for key in ("title", "text")):
        raise ValueError("普通模板需要包含 title 或 text")
    if any(fields.get(key) is not None and not isinstance(fields[key], str) for key in ("title", "text")):
        raise ValueError("普通模板的 title 和 text 必须是字符串")
    return fields


def validate_plain(source: str, context: dict) -> dict:
    fields = plain_fields(source)
    for key, value in fields.items():
        if isinstance(value, str):
            fields[key] = _render(value, context, rich=False)
    return fields


def plain_text(title: str | None, text: str | None) -> str:
    return "\n".join(value for value in (title, text) if value).strip()


def plain_html(fields: dict) -> str:
    title = escape(str(fields.get("title") or ""))
    text = escape(str(fields.get("text") or "")).replace("\n", "<br/>")
    return f"<p><b>{title}</b></p><p>{text}</p>"


_JINJA_SEGMENT = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.S)


def translate_plain(source: str) -> str:
    fields = plain_fields(source)

    def rich_source(value: str) -> str:
        return "".join(
            segment if index % 2 else escape(segment, quote=False).replace("\n", "<br/>\n")
            for index, segment in enumerate(_JINJA_SEGMENT.split(value))
        )

    title = rich_source(str(fields.get("title") or ""))
    text = rich_source(str(fields.get("text") or ""))
    return f"<p><b>{title}</b></p>\n<p>{text}</p>"
