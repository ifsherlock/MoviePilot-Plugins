import pytest


@pytest.mark.parametrize("sample,media_kind", [("movie", "movie"), ("tv", "tv")])
def test_builtin_rich_template_renders_media_and_torrent_links(renderer, parse_html, sample, media_kind):
    context = renderer.sample_context(sample)
    result = parse_html(renderer.render_rich(renderer.DEFAULT_RICH, context))

    assert context["title_year"] in result.text
    assert context["site_name"] in result.text
    assert context["size"] in result.text
    assert (context.get("original_name") or context["torrent_title"]) in result.text
    assert f'https://www.themoviedb.org/{media_kind}/{context["tmdbid"]}' in result.links
    assert context["page_url"] in result.links
    assert "table" in result.tags
    if sample == "tv":
        assert context["season_fmt"] in result.text
        assert context["download_episodes"] in result.text


@pytest.mark.parametrize("sample", ["movie", "tv"])
def test_builtin_plain_template_renders_movie_and_tv(renderer, sample):
    context = renderer.sample_context(sample)
    fields = renderer.validate_plain(renderer.DEFAULT_PLAIN, context)
    text = renderer.plain_text(fields.get("title"), fields.get("text"))

    assert isinstance(fields["title"], str) and fields["title"].strip()
    assert isinstance(fields["text"], str) and fields["text"].strip()
    assert context["title"] in text
    assert context["site_name"] in text
    if sample == "tv":
        assert context["season_fmt"] in text
        assert context["download_episodes"] in text


@pytest.mark.parametrize("empty", [None, ""])
def test_empty_optional_fields_do_not_leave_an_empty_table(renderer, parse_html, empty):
    context = {key: empty for key in renderer.VARIABLES}
    context["title_year"] = "Only a title"
    result = parse_html(renderer.render_rich(renderer.DEFAULT_RICH, context))

    assert "Only a title" in result.text
    assert "table" not in result.tags
    assert "None" not in result.text
    assert result.links == []


def test_missing_optional_fields_and_zero_seeders_are_distinct(renderer, parse_html):
    context = {"title_year": "No seeders", "seeders": 0}
    result = parse_html(renderer.render_rich(renderer.DEFAULT_RICH, context))
    assert "0" in result.cells
    assert "None" not in result.text
    plain = renderer.validate_plain("{'text': '{{ seeders }}'}", context)
    assert plain["text"] == "0"


@pytest.mark.parametrize("expression", ["{{ title }}", "{{ title | e }}"])
def test_rich_variables_are_escaped_exactly_once(renderer, parse_html, expression):
    title = '<script>alert("x")</script> & <b>literal</b>'
    url = 'https://example.com/torrent?q=one&label="two"'
    result = parse_html(renderer.render_rich(
        f'<b>{expression}</b><a href="{{{{ page_url }}}}">details</a>',
        {"title": title, "page_url": url},
    ))

    assert result.tags == ["b", "a"]
    assert result.text == title + "details"
    assert result.links == [url]


def test_plain_text_remains_literal_but_preview_cannot_inject_html(renderer, parse_html):
    title = '<script>bad()</script> & "quoted"'
    fields = renderer.validate_plain(
        "{'title': '{{ title }}', 'text': '{{ description }}'}",
        {"title": title, "description": "line one\n<b>line two</b>"},
    )
    assert fields == {"title": title, "text": "line one\n<b>line two</b>"}
    preview = parse_html(renderer.plain_html(fields))
    assert preview.tags == ["p", "b", "p", "br"]
    assert title in preview.text
    assert "<b>line two</b>" in preview.text


@pytest.mark.parametrize("source", [
    "<script>bad()</script>",
    '<b onclick="bad()">text</b>',
    '<a href="javascript:bad()">text</a>',
    '<a href="https://example.com" href="https://other.example">text</a>',
    "<b><i>text</b></i>",
    "<b>unclosed",
])
def test_illegal_html_is_rejected_instead_of_silently_sent(renderer, source):
    with pytest.raises(ValueError):
        renderer.render_rich(source, {})


@pytest.mark.parametrize("source", ["{{ title.__class__ }}", "{{ title | safe }}"])
def test_templates_cannot_access_python_attributes_or_disable_escaping(renderer, source):
    with pytest.raises(ValueError):
        renderer.render_rich(source, {"title": "example"})


def test_plain_template_translation_preserves_variables_and_literal_markup(renderer, parse_html):
    source = repr({"title": "<literal> {{ title }}", "text": "A & B\n{{ description }}"})
    context = {"title": "Movie & TV", "description": "<script>not markup</script>"}
    plain = renderer.validate_plain(source, context)
    rich = parse_html(renderer.render_rich(renderer.translate_plain(source), context))
    assert rich.tags == ["p", "b", "p", "br"]
    assert plain["title"] in rich.text
    assert plain["text"] in rich.text
