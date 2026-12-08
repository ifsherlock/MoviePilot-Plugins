import json
from inspect import getattr_static
from types import SimpleNamespace

import pytest


def test_hooks_are_idempotent_and_restore_original_descriptors(host, hooks, message):
    hook, _ = hooks
    targets = [
        (host.MessageTemplateHelper, "render"),
        (host.TelegramModule, "_notification_rich_message"),
        (host.Telegram, "_build_rich_message_chunks"),
    ]
    original = [getattr_static(owner, name) for owner, name in targets]
    hook.start()
    installed = [getattr_static(owner, name) for owner, name in targets]
    assert all(before is not after for before, after in zip(original, installed))
    hook.start()
    assert all(getattr_static(owner, name) is saved for (owner, name), saved in zip(targets, installed))
    hook.stop()
    hook.stop()
    assert all(getattr_static(owner, name) is saved for (owner, name), saved in zip(targets, original))
    assert host.MessageTemplateHelper.render(message) is message
    assert host.TelegramModule._notification_rich_message(message) == "host rich body"
    assert host.Telegram._build_rich_message_chunks("normal") == [{"text": "normal"}]


def test_stopping_hooks_does_not_overwrite_a_later_extension(host, hooks, monkeypatch):
    hook, _ = hooks
    hook.start()
    replacement = staticmethod(lambda value: [{"later-extension": value}])
    monkeypatch.setattr(host.Telegram, "_build_rich_message_chunks", replacement)
    hook.stop()
    assert getattr_static(host.Telegram, "_build_rich_message_chunks") is replacement
    assert host.Telegram._build_rich_message_chunks("body") == [{"later-extension": "body"}]


@pytest.mark.parametrize("broadcast", [False, True])
def test_download_telegram_route_survives_serialization_and_preserves_plain_fallback(
    host, hooks, message, parse_html, broadcast
):
    hook, _ = hooks
    if broadcast:
        message.channel = None
    message.image = "https://example.com/cover.jpg?size=large&lang=en"
    torrent = SimpleNamespace(page_url="https://example.com/torrent?id=12&tab=info")
    host.context.update(title_year="Movie <literal> & title", page_url="https://wrong.example")
    hook.start()
    assert host.MessageTemplateHelper.render(message, torrentinfo=torrent) is message
    assert isinstance(message.rich_message, str)
    message.rich_message = json.loads(json.dumps(message.rich_message))
    body = host.TelegramModule._notification_rich_message(message)
    chunks = host.Telegram._build_rich_message_chunks(body)

    assert str(body) == "Plain title\nPlain body"
    assert len(chunks) == 1
    markup = parse_html(chunks[0]["html"])
    assert markup.text.strip() == "Movie <literal> & titletorrent"
    assert markup.links == [torrent.page_url]
    assert [attrs["src"] for tag, attrs in markup.elements if tag == "img"] == [message.image]
    host.original_render.assert_called_once_with(message, torrentinfo=torrent)
    host.builder.build.assert_called_once_with(
        torrentinfo=torrent, include_raw_objects=False, aggregate_music_album=True
    )
    host.original_body.assert_not_called()
    host.original_chunks.assert_not_called()


@pytest.mark.parametrize("case", ["other_channel", "other_event", "missing_torrent", "disabled", "no_result"])
def test_non_target_notifications_are_left_to_the_host(host, hooks, message, case):
    hook, state = hooks
    message.rich_message = "existing host content"
    kwargs = {"torrentinfo": SimpleNamespace(page_url="https://example.com/torrent")}
    if case == "other_channel":
        message.channel = host.NotificationChannel.WeChat
    elif case == "other_event":
        message.ctype = host.ContentType.TransferComplete
    elif case == "missing_torrent":
        kwargs = {}
    elif case == "disabled":
        state.template = None
    elif case == "no_result":
        host.original_render.side_effect = None
        host.original_render.return_value = None
    hook.start()

    result = host.MessageTemplateHelper.render(message, **kwargs)
    assert result is (None if case == "no_result" else message)
    assert message.rich_message == "existing host content"
    host.builder.build.assert_not_called()
    assert host.TelegramModule._notification_rich_message(message) == "host rich body"
    assert host.Telegram._build_rich_message_chunks("normal body") == [{"text": "normal body"}]
    host.original_body.assert_called_once_with(message)
    host.original_chunks.assert_called_once_with("normal body")


def test_disabling_rich_messages_also_disables_already_queued_markup(host, hooks, message):
    hook, state = hooks
    hook.start()
    host.MessageTemplateHelper.render(message, torrentinfo=SimpleNamespace(page_url="https://example.com/torrent"))
    assert message.rich_message
    state.template = None
    assert host.TelegramModule._notification_rich_message(message) is None
    assert message.title == "Plain title"
    assert message.text == "Plain body"


def test_invalid_rich_template_logs_failure_and_keeps_existing_notification(host, hooks, message):
    hook, state = hooks
    state.template = "<script>unsupported</script>"
    message.rich_message = "host fallback"
    hook.start()
    result = host.MessageTemplateHelper.render(
        message, torrentinfo=SimpleNamespace(page_url="https://example.com/torrent")
    )
    assert result is message
    assert message.rich_message == "host fallback"
    assert (message.title, message.text) == ("Plain title", "Plain body")
    host.logger.warning.assert_called_once()


def test_unexpected_host_failure_is_not_silently_swallowed(host, hooks, message):
    hook, _ = hooks
    host.builder.build.side_effect = RuntimeError("host builder unavailable")
    hook.start()
    with pytest.raises(RuntimeError, match="host builder unavailable"):
        host.MessageTemplateHelper.render(
            message, torrentinfo=SimpleNamespace(page_url="https://example.com/torrent")
        )
