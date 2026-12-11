from sweetlands.review.preview import effect, preview


def test_expression_and_branches():
    node = {
        "op": "if",
        "cond": {"test": "holding", "resource": "wax", "at_least": 3},
        "then": {
            "op": "repeat",
            "per": "samples",
            "effect": {"op": "gain", "res": {"ink": {"mul": [2, {"count": "dots"}]}}},
        },
        "else": {"op": "manual", "note_ref": "check"},
    }
    assert (
        effect(node)
        == "wax 보유량 3 이상이면 samples마다 반복 (ink (2 × dots 개수) 획득), 그 외에는 직접 확인 · check"
    )
    assert preview({"abilities": [{"trigger": "income", "effect": node}]}) == [
        "능력 1 수입 시 효과 · " + effect(node)
    ]


def test_choice_and_order():
    value = {
        "op": "seq",
        "effects": [
            {"op": "draw", "n": 2, "up_to": True},
            {
                "op": "choice",
                "pick": 1,
                "options": [{"op": "take_disc"}, {"op": "return_disc"}],
            },
        ],
    }
    assert effect(value) == "최대 2장 뽑기 → 1개 선택 (디스크 가져오기 / 디스크 반납)"
