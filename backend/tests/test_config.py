from app.config import Settings


def test_settings_read_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h/db")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "very-secret-token")
    settings = Settings(_env_file=None)
    assert settings.telegram_chat_id == 12345
    assert settings.tz == "Asia/Kolkata"


def test_empty_values_become_none(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h/db")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    settings = Settings(_env_file=None)
    assert settings.telegram_chat_id is None
    assert settings.groq_api_key is None


def test_secrets_are_hidden_in_output(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h/db")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "very-secret-token")
    monkeypatch.setenv("GROQ_API_KEY", "groq-secret")
    settings = Settings(_env_file=None)
    shown = repr(settings) + str(settings.model_dump())
    assert "very-secret-token" not in shown
    assert "groq-secret" not in shown
    assert settings.telegram_bot_token.get_secret_value() == "very-secret-token"
