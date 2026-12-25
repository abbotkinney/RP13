# Project editorial draft: draft-kinney-rp13-lweb-00

An editorial restatement of RFC0001-DRAFT, formatted in the style of an Internet-Draft
(Experimental). This is a project document, has not been submitted to the IETF, and is
not an IETF publication or endorsement. It adds no wire behavior; RFC0001-DRAFT remains
the project's normative authority. Appendix B records proposed profiles (Ghost envelope, Bell, RP-13 TV) that
still need change proposals before adoption.

    python3 drafts/gen_vectors.py        # regenerate vectors.json from the Python reference
    node drafts/check_vectors_js.mjs     # replay them through the JavaScript engine (26/26)

Compatibility clarification: the current Python and JavaScript engines both install a
blank 600-octet FAX baseline on the first HELLO that advertises CAP_FAX. Repeated CAP_FAX
HELLOs preserve the existing framebuffer; removing CAP_FAX or expiring the peer lease
removes it. The vector replay now exercises this lifecycle directly, without an explicit
baseline-install call after HELLO. RFC0001 §10.1 states the same existing behavior.

Next steps toward a real IETF submission: convert to xml2rfc v3 (kramdown-rfc), check it
with idnits, and post it to the datatracker. Then discuss it on a related list (lpwan/iotops).
