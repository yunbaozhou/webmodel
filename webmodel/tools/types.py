"""Argument types shared by the tools: steps, conditions, ids."""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, Field

Condition = dict[str, Any]


class Step(BaseModel):
    """One browser step. Give `element` (id from the page model) or `target` (visible text/label)."""
    action: Literal["click", "dblclick", "hover", "fill", "type", "select", "check", "uncheck", "press", "set_value",
                    "upload", "download", "goto", "back", "reload", "wait", "wait_for", "scroll", "scroll_until",
                    "extract_text", "extract_table", "extract_list", "assert_text"]
    element: Optional[str] = Field(None, description="element id from the page model, e.g. 'e4'")
    target: Optional[str] = Field(None, description="instead of element: visible name/label, e.g. '登录'")
    value: Optional[Any] = Field(None, description="fill/type text (may contain {{secret:NAME}}), select option label, "
                                                   "press key, goto url, wait ms, wait_for/scroll_until/assert_text text, "
                                                   "upload file name (see list_files)")
    as_: Optional[str] = Field(None, alias="as", description="output name for extract_text/extract_table/extract_list/download")
    expect: Optional[Condition] = Field(None, description="post-condition, all keys must hold: text, no_text, url_contains, "
                                                          "title_contains, element, no_element. Step fails otherwise")
    when: Optional[Condition] = Field(None, description="pre-condition (same keys as expect); step is skipped if false")
    optional: Optional[bool] = Field(None, description="failure does not stop the batch")
    retry: Optional[int] = Field(None, description="retries on failure (0-5)")
    dialog: Optional[Literal["accept", "dismiss"]] = Field(None, description="how to answer a browser confirm() this step "
                                                                            "triggers (default: dismiss)")
    page: Optional[str] = Field(None, description="page_id the step was recorded on (workflows only)")

    model_config = {"populate_by_name": True}

    def to_dict(self) -> dict:
        return self.model_dump(by_alias=True, exclude_none=True)


def _steps(steps) -> list[dict]:
    return [s.to_dict() if isinstance(s, Step) else dict(s) for s in (steps or [])]

SessionId = Annotated[str, Field(description="id returned by open_session")]

PageId = Annotated[str, Field(description="page id, e.g. 'erp.example.com/orders/{id}' (see list_pages)")]
