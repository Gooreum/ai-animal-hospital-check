"""서로 다른 근거가 함께 있는지 확인해 판정한다."""


def classify(signals, matched=True, active=True, ambiguous=False):
    codes = {signal if isinstance(signal, str) else signal.get("code") for signal in signals}
    if ambiguous or "ambiguous" in codes:
        return "hold"
    if codes & {"old_closed_record", "renamed_at_address", "other_region"}:
        return "hold"
    # 최근 폐업 기록은 근거가 하나 더 붙으면 확인 대상이다.
    if "closed" in codes and codes & {"single_ai", "no_reopen", "successor_at_address", "others_agree_with_ledger"}:
        return "check"
    if "closed" in codes:
        return "hold"
    primary = codes & {"phone_differs", "address_differs", "district_differs"}
    # 한 AI만 든 것은 덧붙는 근거일 뿐이라 판정을 올리지 않는다.
    if len(primary) >= 2 or (primary and "others_agree_with_ledger" in codes):
        return "check"
    if primary or "dong_elsewhere" in codes:
        return "hold"
    if not matched:
        return "unknown"
    return "match" if active else "hold"
