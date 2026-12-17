// Version 2 boundary only. MNP hydration is deliberately not enabled.
export const MNP_ADAPTER_STATUS=Object.freeze({enabled:false,version:"deferred-v3",reason:"Identity, hydration, cache admission and splice contracts are not ratified for this map release."});
export function fromMNP(){throw new Error("MNP adapter is intentionally disabled in LWeb Map v1; no MNP records are accepted or hydrated.");}
