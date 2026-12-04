# U2-F receiver-clock boundary witness

The older v21/v23 receiver-as-of diagnostics and the newer U2-F pre-packet
bars use different boundary rules. v21/v23 include receiver-time ties for
their diagnostic rows. U2-F excludes packets arriving at the exact
decision millisecond from that decision's feature cursor. The root
point-in-time store concerns availability/lifecycle of candle and universe
records and does not independently replay this Coinbase L2 cursor.
None of these establishes when a downstream feature finished computing.

For a bounded pinned archive, use the existing U2-F Python entry point with
`receiver_clock_witness=True`. The F6 hot path records the latest per-product
L2 sequence and receive clock at each grid decision. The existing second
packet-reader pass verifies the tuple before it incorporates any packets at
that millisecond. All grid points including the initial one must match.
No third parser pass, baseline retuning, or main/canonical branch change.
The optional receipt contains only counts, a digest, and explicit limits;
without it the original output remains unchanged.

## Local archive evidence

The exact existing Q7 BTC receipt hash
`417942c79a9855b2ce20affc2c25c5e8e16428e8771fa44de54ff29d52f547a0`
was re-read. It has 118 return bars and hence 119 grid points; the earlier
12-bar prose was an incorrect transcription. The new receipt matches that
JSON exactly after removing the optional witness. Of 119 grid points, two
were at a packet receive millisecond and the verifier kept the prior
cursor. ETH retains the strict final-unclosed-position rejection;
no liquidation or fabricated fill. Private aggregate receipt SHA-256:
`2ae6caa494b6a8f60daa695174719d873aae68470af487a8daa16dff57f4d391`.

Independent tests mutate the source cursor to include a tied packet and
remove a grid point; both fail. The witness does not establish exchange
clock calibration, publication/computation availability, point-in-time
labels, OOS performance, or trading authority. Roll back by reverting the
isolated development commit.

64 targeted tests passed locally, including v21/v23 comparison and original
one-hour parity (152,069 packets). The v23 fixture files were initially
missing in the checkout; matching private originals supplied them locally.
Repository Ruff passed on tracked code. Original fixtures are not published.
