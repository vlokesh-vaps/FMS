from __future__ import annotations

import asyncio

import pymupdf as fitz
import httpx
import pytest

from app.ai.config import AISettings
from app.ai.security.auth import issue_dev_token
from app.ai.security.rate_limit import TenantRateLimiter
from app.main import app


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.mark.asyncio
async def test_ten_concurrent_erp_tenants_isolated():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        async def _call_erp(idx: int):
            mi_id = f"erp-tenant-{idx}"
            token = issue_dev_token(mi_id=mi_id)
            pdf = _make_pdf(f"Confidential ERP {idx} Financial Summary. Revenue is 100{idx}.")
            res = await ac.post(
                "/api/v1/summary/summarize",
                headers={"Authorization": f"Bearer {token}"},
                files={"file": (f"erp_{idx}.pdf", pdf, "application/pdf")},
                data={"detail_level": "brief", "export_format": "pdf"},
            )
            return mi_id, token, res

        results = await asyncio.gather(*[_call_erp(i) for i in range(1, 11)])
        assert len(results) == 10
        for mi_id, token, res in results:
            assert res.status_code == 200, f"{mi_id} failed: {res.text}"
            body = res.json()
            assert body["status"] == "completed"

        # Verify cross-tenant download isolation between ERP-1 and ERP-2
        _, token1, res1 = results[0]
        _, token2, _ = results[1]
        dl_url_1 = res1.json()["download_url"]
        ok_dl = await ac.get(dl_url_1, headers={"Authorization": f"Bearer {token1}"})
        assert ok_dl.status_code == 200
        blocked_dl = await ac.get(dl_url_1, headers={"Authorization": f"Bearer {token2}"})
        assert blocked_dl.status_code == 403


@pytest.mark.asyncio
async def test_per_tenant_rate_limit_does_not_block_other_erps():
    cfg = AISettings(tenant_rpm=3, tenant_max_concurrent=2, global_heavy_concurrency=4)
    limiter = TenantRateLimiter(cfg)

    for _ in range(3):
        await limiter.check_rate_limit("noisy-erp")

    with pytest.raises(Exception) as exc_info:
        await limiter.check_rate_limit("noisy-erp")
    assert getattr(exc_info.value, "status_code", None) == 429

    # Another ERP remains completely unaffected
    await limiter.check_rate_limit("healthy-erp")
