from pathlib import Path

import pytest

from monitor_ri.config import DEFAULT_DOC_TYPES, ConfigError, load_config


def env_base(**over):
    env = {
        "TICKERS": "PETR4",
        "ANTHROPIC_API_KEY": "sk-ant-secreta",
        "CALLMEBOT_PHONE": "5511999999999",
        "CALLMEBOT_APIKEY": "123456",
        "STATE_SALT": "sal",
    }
    env.update(over)
    return env


def test_tickers_normalizados():
    cfg = load_config(env_base(TICKERS=" petr4, vale3 ,,ITUB4 "))
    assert cfg.tickers == ["PETR4", "VALE3", "ITUB4"]


def test_tickers_duplicados_removidos():
    assert load_config(env_base(TICKERS="PETR4,petr4")).tickers == ["PETR4"]


def test_doc_types_padrao():
    assert load_config(env_base()).doc_types == DEFAULT_DOC_TYPES


def test_doc_types_customizado():
    assert load_config(env_base(DOC_TYPES="Fato Relevante, Assembleia")).doc_types == ["Fato Relevante", "Assembleia"]


def test_segredo_obrigatorio_ausente():
    env = env_base()
    del env["CALLMEBOT_APIKEY"]
    with pytest.raises(ConfigError, match="CALLMEBOT_APIKEY"):
        load_config(env)


def test_tickers_vazio_e_erro():
    with pytest.raises(ConfigError):
        load_config(env_base(TICKERS=" , "))


def test_state_path_padrao():
    assert load_config(env_base()).state_path == Path("state/state.json")


def test_healthcheck_vazio_e_none():
    assert load_config(env_base(HEALTHCHECK_URL="")).healthcheck_url is None
    assert load_config(env_base(HEALTHCHECK_URL="https://hc/x")).healthcheck_url == "https://hc/x"


def test_erro_de_config_nao_vaza_valores():
    env = env_base(TICKERS="")
    with pytest.raises(ConfigError) as e:
        load_config(env)
    assert env["ANTHROPIC_API_KEY"] not in str(e.value)
