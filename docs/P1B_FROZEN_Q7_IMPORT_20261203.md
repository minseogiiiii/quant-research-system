# P1-B offline frozen Q7 import

P1 run 47070359841 at 9f8d59c0c4b502685a938e8b924209c1d7dfc637: 139 tests, 2 subtests, lint/vendor PASS. Artifact 15701926533 server SHA-256 c313f10ea3820bc8c25fd1c71ad1aecddc0df36af21313c7999aee3025fbfe80.

Existing original Q7 package and F7 120s manifest pins reused, no new source trust rules. The operator downloads the original private release using their authorized GitHub account to a local path; do not share credentials in chat. The import command runs offline, verifies exact ZIP size/hash via original Q13, extracts only the pinned manifest and listed chunks with bounded streaming and hashes, rechecks package bytes, imports with original H13 and leaves existing package untouched. No execution of archived code and no upload. Existing H13 rejects duplicate, overlap and ineligible sources. Synthetic extraction fixture is only tested in isolated helper, no production CLI fixture option. Tests do not establish Q7 available or actual 120s research run. No new capture or deployment.

From repository root on an authorized POSIX host with dependencies installed:

PYTHONPATH=btc_eth_terminal/backend:btc_eth_terminal/scripts:.github/scripts python btc_eth_terminal/scripts/p1b_frozen_q7_import.py --release-zip /absolute/path/BTC_ETH_V36_3_R5_Q7_VERIFIED_ENGINEERING_CANDIDATE.zip --store /absolute/private/store

PYTHONPATH=btc_eth_terminal/backend:btc_eth_terminal/scripts python btc_eth_terminal/scripts/h13_native_store.py --root /absolute/private/store inventory --reaudit-raw

Parent directory of store must exist, store must be private, disk admission remains required. Local trusted stable filesystem assumption. Exact Q7 ZIP still unavailable to current CI (HTTP401 previously observed); no repeated credential retries here. The import only addresses Q7 120s source, not v34 original or R14. No OOS or alpha approval. After actual source import, run unchanged F7 real gate and U2-F per-product execution; report any rejection, no imputation. One 120s source is insufficient to establish profitability.
