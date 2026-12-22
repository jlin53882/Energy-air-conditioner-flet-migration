"""公式圖：共用服務的快取與退回文字、16 條手算公式實際可畫、白底／透明背景兩條路徑。"""

from __future__ import annotations

import io
import warnings

import pytest

from application.engineering import formula_image as fi
from application.engineering.piping_design.manual_formulas import R32_FORMULAS, formula_for


class _Counting:
    def __init__(self, result=b"\x89PNG-fake") -> None:
        self.calls, self.result = [], result

    def image(self, latex, style):
        self.calls.append((latex, style))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _real_provider():
    figures = pytest.importorskip("infrastructure.engineering_reports.figures")
    if figures.configure_fonts() is None:
        pytest.skip("系統未安裝 CJK 字型：公式圖字型相關測試跳過（不代表通過）")
    return figures.MatplotlibFormulaProvider()


def test_service_caches_by_version_latex_and_style(monkeypatch):
    provider = _Counting()
    service = fi.FormulaImageService(provider)
    assert service.image("x", fi.UI_STYLE) == service.image("x", fi.UI_STYLE)
    assert len(provider.calls) == 1  # 相同 LaTeX＋樣式只畫一次
    service.image("x", fi.DEFAULT_STYLE)
    assert len(provider.calls) == 2  # 樣式不同要重畫
    monkeypatch.setattr(fi, "STYLE_VERSION", "fm-next")
    service.image("x", fi.UI_STYLE)
    assert len(provider.calls) == 3  # 樣式版本變動後重畫


def test_service_failures_fall_back_without_raising_and_are_cached():
    bad = _Counting(RuntimeError("boom"))
    service = fi.FormulaImageService(bad)
    assert service.image("x") is None and service.image("x") is None
    assert len(bad.calls) == 1
    assert fi.FormulaImageService(None).image("x") is None
    assert fi.FormulaImageService(_Counting()).image("   ") is None


def test_sixteen_manual_formulas_render_without_missing_glyphs():
    provider = _real_provider()
    assert len(R32_FORMULAS) == 16 and len({f.id for f in R32_FORMULAS}) == 16
    service = fi.FormulaImageService(provider)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for item in R32_FORMULAS:
            data = service.item_image(item, fi.UI_STYLE)
            assert data is not None and data[:4] == b"\x89PNG", f"{item.id} 退回文字：{item.latex}"
            assert "\\big" not in item.latex and item.text_fallback
    missing = [str(w.message) for w in caught if "missing from" in str(w.message) or "Glyph" in str(w.message)]
    assert not missing, missing[:3]


def test_unsupported_latex_returns_none_so_ui_shows_text():
    provider = _real_provider()
    assert fi.FormulaImageService(provider).image(r"\big( x \big)") is None


def test_white_and_transparent_backgrounds_are_separate_paths():
    provider = _real_provider()
    matplotlib_image = pytest.importorskip("matplotlib.image")
    white = matplotlib_image.imread(io.BytesIO(provider.image(r"x = y", fi.DEFAULT_STYLE)), format="png")
    clear = matplotlib_image.imread(io.BytesIO(provider.image(r"x = y", fi.UI_STYLE)), format="png")
    assert tuple(white[0, 0][:3]) == (1.0, 1.0, 1.0) and (white.shape[2] == 3 or white[0, 0][3] == 1.0)
    assert clear.shape[2] == 4 and clear[0, 0][3] == 0.0  # 透明背景


def test_textbook_formulas_and_text_only_steps():
    assert formula_for("ex194", 2, "x").latex and formula_for("ex192", 1, "教材圖表查單位壓降").latex == ""
    assert formula_for("ex192", 1, "教材圖表查單位壓降").text_fallback == "教材圖表查單位壓降"


def test_pdf_formula_filename_carries_style_version(tmp_path):
    pytest.importorskip("reportlab")
    from infrastructure.engineering_reports.pdf import PdfFontError, markdown_to_pdf

    try:
        markdown_to_pdf("# t\n\n```math\nx = y\n```\n", tmp_path / "a.pdf", base_dir=tmp_path, title="t", work_dir=tmp_path / "f")
    except PdfFontError:
        pytest.skip("系統未安裝 CJK 字型")
    assert any(p.name.startswith(fi.STYLE_VERSION + "_") for p in (tmp_path / "f").glob("*.png"))
