"""Spec 06 M2: the API's shapes mirror the flows' types exactly, both ways, through JSON."""

import dataclasses

from tendersure import flows
from tendersure_api import schemas as S

DRAFT = flows.Draft("r12", "Supply of office stationery", "GENERAL", ["Paper"], ["min G5"], ["Foreman"],
                    ["(Mixer, Pick up)"], True, ["a question"])


def test_a_draft_maps_both_ways_through_json_without_loss():
    again = S.Draft.model_validate_json(S.Draft.of(DRAFT).model_dump_json()).core()
    assert again == DRAFT and type(again) is flows.Draft


def test_the_api_lists_exactly_the_core_fields():
    assert set(S.Draft.model_fields) == {f.name for f in dataclasses.fields(S.Draft.CORE)}   # drift fails here


def test_an_ingest_result_maps(corpus, tmp_path):
    r = flows.ingest(str(corpus), str(tmp_path / "bank.sqlite"), str(tmp_path / "reports"), flows.Source("past"))
    out = S.IngestResult.model_validate_json(S.IngestResult.of(r).model_dump_json())
    assert out.sheets == r.sheets and out.added == r.added
