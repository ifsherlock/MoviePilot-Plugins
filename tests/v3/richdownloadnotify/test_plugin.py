from types import SimpleNamespace

import pytest
from fastapi import HTTPException


@pytest.mark.parametrize("enabled", [True, False])
def test_initialization_preserves_custom_template_and_enabled_state(host, plugin, enabled):
    source = "  <b>Custom {{ title_year }}</b>  "
    config = {"enabled": enabled, "rich_template": source}
    plugin.init_plugin(config)
    first_hook = host.MessageTemplateHelper.render
    plugin.init_plugin(config)

    assert plugin.get_state() is enabled
    assert plugin.get_form()[1] == config
    assert host.MessageTemplateHelper.render is first_hook
    assert config == {"enabled": enabled, "rich_template": source}
    plugin.update_config.assert_not_called()


def test_editor_uses_exported_defaults_without_overwriting_existing_plain_template(host, plugin):
    plugin.init_plugin()
    user = SimpleNamespace(name="test-admin")
    default = plugin.editor(user)
    assert default["rich_template"] == host.module.DEFAULT_RICH
    assert default["plain_template"] == host.module.DEFAULT_PLAIN
    assert default["enabled"] is True
    assert default["can_test"] is False

    custom = "{'title': 'Existing {{ title }}', 'text': 'Existing plain body'}"
    host.config.values[host.templates_key] = {host.download_key: custom}
    assert plugin.editor(user)["plain_template"] == custom
    host.config.set.assert_not_called()
    plugin.update_config.assert_not_called()


def test_rich_save_persists_before_exposing_new_disabled_configuration(host, plugin):
    old = {"enabled": True, "rich_template": "<b>Previous template</b>"}
    new = {"enabled": False, "rich_template": "<b>{{ title_year }}</b>"}
    plugin.init_plugin(old)

    def persist(config):
        assert config == new
        assert plugin.get_form()[1] == old
        return True

    plugin.update_config.side_effect = persist
    result = plugin.save(host.module.TemplateEdit(mode="rich", template=new["rich_template"], enabled=False))
    assert result == {"success": True}
    assert plugin.get_form()[1] == new
    assert plugin.get_state() is False
    plugin.update_config.assert_called_once_with(new)
    host.config.set.assert_not_called()


@pytest.mark.parametrize("mode", ["rich", "plain"])
@pytest.mark.parametrize("failure", ["false", "exception"])
def test_failed_save_never_reports_success_or_changes_active_configuration(host, plugin, mode, failure):
    old = {"enabled": True, "rich_template": "<b>Previous template</b>"}
    plugin.init_plugin(old)
    original_templates = {host.download_key: "{'title': 'Previous plain'}", "other-kind": "untouched"}
    host.config.values[host.templates_key] = original_templates
    writer = plugin.update_config if mode == "rich" else host.config.set
    writer.side_effect = RuntimeError("storage unavailable") if failure == "exception" else None
    writer.return_value = False
    template = "<b>New template</b>" if mode == "rich" else "{'title': 'New template'}"

    with pytest.raises(RuntimeError if failure == "exception" else HTTPException) as caught:
        plugin.save(host.module.TemplateEdit(mode=mode, template=template, enabled=False))
    if failure == "false":
        assert caught.value.status_code == 500
    else:
        assert str(caught.value) == "storage unavailable"
    assert writer.call_count == 1
    assert plugin.get_form()[1] == old
    assert host.config.values[host.templates_key] is original_templates
    assert original_templates == {host.download_key: "{'title': 'Previous plain'}", "other-kind": "untouched"}


def test_plain_save_changes_only_download_template_and_preserves_rich_configuration(host, plugin):
    old_rich = {"enabled": False, "rich_template": "<b>Custom rich template</b>"}
    plugin.init_plugin(old_rich)
    previous = {host.download_key: "{'title': 'Old'}", "transfer.complete": "Keep transfer template"}
    host.config.values[host.templates_key] = previous
    template = "{'title': '{{ title_year }}', 'text': '{{ site_name }}'}"

    result = plugin.save(host.module.TemplateEdit(mode="plain", template=template))
    assert result == {"success": True}
    assert host.config.values[host.templates_key] == {
        host.download_key: template, "transfer.complete": "Keep transfer template"
    }
    assert previous == {host.download_key: "{'title': 'Old'}", "transfer.complete": "Keep transfer template"}
    assert plugin.get_form()[1] == old_rich
    host.config.set.assert_called_once()
    plugin.update_config.assert_not_called()


def test_validation_checks_tv_branch_before_persisting_any_configuration(host, plugin):
    old = {"enabled": True, "rich_template": "<b>Old template</b>"}
    plugin.init_plugin(old)
    source = "{% if type == '电视剧' %}<script>bad()</script>{% else %}<b>{{ title_year }}</b>{% endif %}"
    with pytest.raises(HTTPException) as caught:
        plugin.save(host.module.TemplateEdit(mode="rich", template=source))
    assert caught.value.status_code == 422
    assert plugin.get_form()[1] == old
    plugin.update_config.assert_not_called()
    host.config.set.assert_not_called()


def test_api_routes_dispatch_to_the_correct_authenticated_operations(host, plugin, parse_html):
    routes = {(route["path"], tuple(route["methods"])): route for route in plugin.get_api()}
    expected = {
        ("/editor", ("GET",)): plugin.editor,
        ("/editor", ("PUT",)): plugin.save,
        ("/preview", ("POST",)): plugin.preview,
        ("/translate", ("POST",)): plugin.translate,
        ("/test", ("POST",)): plugin.test_notification,
    }
    assert len(plugin.get_api()) == len(routes) == len(expected)
    assert routes.keys() == expected.keys()
    for key, endpoint in expected.items():
        assert routes[key]["endpoint"] == endpoint
        assert routes[key]["auth"] == "bear"

    preview = routes[("/preview", ("POST",))]["endpoint"](
        host.module.TemplatePreview(mode="rich", sample="movie", template="<b>{{ title_year }}</b>")
    )
    assert parse_html(preview["html"]).text == host.renderer.sample_context("movie")["title_year"]
    plugin.update_config.assert_not_called()
    host.config.set.assert_not_called()


def test_stopping_plugin_restores_host_and_allows_reinitialization(host, plugin):
    original = host.MessageTemplateHelper.render
    config = {"enabled": True, "rich_template": "<b>{{ title_year }}</b>"}
    plugin.init_plugin(config)
    assert host.MessageTemplateHelper.render is not original
    plugin.stop_service()
    plugin.stop_service()
    assert host.MessageTemplateHelper.render is original
    plugin.init_plugin(config)
    assert host.MessageTemplateHelper.render is not original
    assert plugin.get_form()[1] == config
