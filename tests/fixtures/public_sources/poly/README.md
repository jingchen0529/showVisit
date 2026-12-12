# Public Poly response fixtures

Captured by anonymous, read-only HTTP requests on 2026-12-09, Asia/Shanghai.
No account cookies, tokens or personal information were used.

- `fcchbj_list_p1/2`: `/platform-backend/good/shop-pc/products`, theatre 683,
  page 1/2, size 10. Request pages are one-based; response `current` is zero-based.
- `fcchbj_detail/shows/price`: product 10094700, show 17669600.
- `polyt_beijing_p1/2`: `/platform-backend/good/search-products`, city 110100.
- `polyt_detail_six/shows_six/price_six`: product 9672400, show 16839800.

These are complete public API envelopes. Tests create explicit in-memory variants
for partial errors, malformed responses, sold-out grades and package policies.
The captured discounted prices demonstrate that `price` is the displayed price,
whereas `actuallyPrice` can still contain the undiscounted face value.
