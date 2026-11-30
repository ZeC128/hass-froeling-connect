"""Writing GEN_3200 parameters (heating curve etc.)."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.froeling_connect.api import (
    FroelingApiError,
    FroelingConnectClient,
    api_value,
    extract_params,
    is_writable_number,
)

FID = 4711

CIRCUIT = {
    "topView": {
        "pictureParams": {
            "actualFlowTemp": {
                "id": "3_21", "name": "actualFlowTemp", "displayName": "Vorlauf-Isttemperatur",
                "parameterType": "NumValueObject", "value": "31", "unit": "°C",
                "minVal": "-16000", "maxVal": "16000", "editable": False,
            },
        },
        "configParams": {
            "flowTempAtMinus10": {
                "id": "7_87", "name": "flowTempAtMinus10", "displayName": "Vorlauf bei -10°C",
                "parameterType": "NumValueObject", "value": "40", "unit": "°C",
                "minVal": "10", "maxVal": "110", "editable": True,
            },
            "mode": {
                "id": "9_9989", "name": "mode", "displayName": "Betriebsart",
                "parameterType": "StringValueObject", "value": "1", "unit": "",
                "minVal": "0", "maxVal": "5", "editable": True,
                "stringListKeyValues": {"0": "Aus", "1": "Auto"},
            },
            "pump": {
                "id": "17_0", "name": "pump", "displayName": "Pumpe",
                "parameterType": "NumValueObject", "value": "1", "unit": "",
                "minVal": "0", "maxVal": "1", "editable": True,
            },
        },
    }
}


def _by_id(params):
    return {p.param_id: p for p in params}


def test_editable_numeric_carries_limits():
    p = _by_id(extract_params(CIRCUIT, FID, "300_3100"))["7_87"]
    assert (p.editable, p.min_value, p.max_value) == (True, 10.0, 110.0)
    assert is_writable_number(p)


def test_read_only_enum_and_boolean_are_not_writable_numbers():
    by_id = _by_id(extract_params(CIRCUIT, FID, "300_3100"))
    assert by_id["3_21"].editable is False
    assert not is_writable_number(by_id["3_21"])
    assert not is_writable_number(by_id["9_9989"])  # enum: no number entity
    assert not is_writable_number(by_id["17_0"])  # boolean


def test_missing_or_broken_limits_are_not_writable():
    leaf = dict(CIRCUIT["topView"]["configParams"]["flowTempAtMinus10"])
    for broken in ({"minVal": None}, {"maxVal": "abc"}, {"minVal": "50", "maxVal": "50"}):
        (p,) = extract_params({"x": leaf | broken}, FID, "c")
        assert not is_writable_number(p), broken
    del leaf["editable"]
    (p,) = extract_params({"x": leaf}, FID, "c")
    assert not is_writable_number(p)


@pytest.mark.parametrize(("value", "expected"), [(42.0, 42), (42, 42), (21.5, 21.5)])
def test_api_value_sends_whole_numbers_as_int(value, expected):
    out = api_value(value)
    assert out == expected and type(out) is type(expected)


class _Res:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self._body

    async def text(self):
        return str(self._body)


class _Session:
    def __init__(self, responses):
        self.calls, self._responses = [], list(responses)

    def put(self, url, **kwargs):
        self.calls.append(("PUT", url, kwargs))
        return self._responses.pop(0)


def _client(session):
    client = FroelingConnectClient(session=session, username="u", password="p")
    client._token = "t"
    client.user_id = 1
    return client


def test_set_parameter_puts_value():
    session = _Session([_Res(200, {"code": "IFCS_parameterUpdateSent"})])
    asyncio.run(_client(session).set_parameter(FID, "7_87", 42))
    ((method, url, kwargs),) = session.calls
    assert method == "PUT"
    assert url == f"https://connect-api.froeling.com/fcs/v1.0/resources/user/1/facility/{FID}/parameter/7_87"
    assert kwargs["json"] == {"value": 42}
    assert kwargs["headers"]["Authorization"] == "t"


def test_set_parameter_relogs_in_once_on_401():
    session = _Session([_Res(401, {}), _Res(200, {})])
    client = _client(session)
    logins = []

    async def fake_login():
        logins.append(1)
        client._token = "t2"

    client.login = fake_login  # type: ignore[method-assign]
    asyncio.run(client.set_parameter(FID, "7_87", 42))
    assert len(logins) == 1
    assert [c[2]["headers"]["Authorization"] for c in session.calls] == ["t", "t2"]


def test_set_parameter_raises_on_error():
    session = _Session([_Res(400, {"code": "nope"})])
    with pytest.raises(FroelingApiError):
        asyncio.run(_client(session).set_parameter(FID, "7_87", 42))


def test_only_heating_curve_is_enabled_by_default():
    from custom_components.froeling_connect.api import number_enabled_by_default

    leaf = CIRCUIT["topView"]["configParams"]["flowTempAtMinus10"]
    (curve,) = extract_params({"x": leaf}, FID, "c")
    (other,) = extract_params({"x": leaf | {"name": "frostProtectionTemp"}}, FID, "c")
    assert number_enabled_by_default(curve)
    assert not number_enabled_by_default(other)
