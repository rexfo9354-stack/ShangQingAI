---
name: p10-competitor-link-verify
description: Verify the P10 industry competitor linking feature (match candidates, link, comparison block, unlink) end to end. Use when the user asks to validate, check, or test P10 竞品关联, SaaS industry entity competitor association, or the industry competitor match/link flow. Do not use for unrelated page checks.
---

# P10 Competitor Link Verify

Validate the industry↔competitor association on SaaS/P11/P12 pages. Server must be running on http://127.0.0.1:5559. Always restore the entity to unlinked at the end so no test data lingers.

## 1. Server health

`GET /api/status` must return 200 with `db: true`.

## 2. API link round-trip

1. `GET /api/industry/saas?limit=5` — pick the first entity (Notion, id=1).
2. `GET /api/competitors` — pick a competitor with `product_count > 0` (tecovas.com id=1).
3. `POST /api/industry/saas/<entity_id>/link` body `{"competitor_id": <id>}` — assert response includes `competitor` with a `comparison` object containing `product_count`, `price_min`, `price_max`, `price_avg`, `review_count`, `ad_count`, all numeric.
4. `GET /api/industry/saas/<entity_id>` — assert `competitor_id` equals the id and `competitor` block is present.
5. `POST /api/industry/saas/<entity_id>/link` body `{"competitor_id": null}` — assert `competitor_id` is empty and `competitor` key is gone.

## 3. Browser UI check

Open `http://127.0.0.1:5559/?view=p10`.

- Click 详情 on a row → drawer opens, shows 竞品关联 heading and 匹配竞品 button.
- Click 匹配竞品 → either candidate rows (name/domain/score/reason + 关联 button) or the empty hint 「库内竞品中未找到相似名称/厂商，可先添加竞品监控。」.
- To exercise the linked state, pre-link via API first, then reopen 详情 → assert 已关联 alert and a 5-row comparison table (价格区间/评分/评论量/热度·商品数/广告素材数) with real numbers in 竞品库内监控 column. Click 解除关联 → table disappears, 匹配竞品 returns.
- Assert console has no errors.

## 4. Cleanup

Confirm `GET /api/industry/saas/<entity_id>` returns `competitor_id` null. Report PASS/FAIL/BLOCKED per step with the actual comparison numbers as evidence.
