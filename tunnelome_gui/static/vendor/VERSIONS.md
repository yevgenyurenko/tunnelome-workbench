# Vendored browser dependencies

Task 07A uses unmodified prebuilt distributions of the following free, open-source projects. Runtime launch does not require Node.js, npm, a CDN, or network access.

| Component | Version | Source | License |
|---|---:|---|---|
| Mol* (`molstar`) | 4.18.0 | https://cdn.jsdelivr.net/npm/molstar@4.18.0/build/viewer/ | MIT; see `molstar/LICENSE` |
| Plotly.js (`plotly.js-dist-min`) | 2.35.3 | https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.3/plotly.min.js | MIT; see `plotly/LICENSE` |

The scientific core remains Python-standard-library-only. These JavaScript distributions provide rendering only; they do not calculate or redefine exported scientific metrics.
