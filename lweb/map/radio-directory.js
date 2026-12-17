// Curated public directory records for West Los Angeles amateur-radio communities.
// These are discovery seeds, not live RF observations, LWeb members, or relay permissions.
export const RADIO_DIRECTORY_SOURCE = Object.freeze({
  id: "la-amateur-radio-directory",
  label: "West Los Angeles amateur-radio community directory",
  policy: "Publicly listed community and repeater records; not live monitoring or authorization."
});

export function buildRadioDirectoryBundle({ now = Date.now() } = {}) {
  const observedAt = now / 1000;
  const source = RADIO_DIRECTORY_SOURCE.id;
  const nodes = [
    {
      id: "external:ham:radionet-la",
      label: "RadioNet LA · veterans wellness net",
      kind: "amateur-radio-community",
      source,
      sourceUrl: "https://www.radionet.vet/",
      sourceRecordId: "radionet-la",
      lat: null,
      lon: null,
      role: "Open amateur-radio community for veterans and other licensed operators",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      provenance: "Official RadioNet LA website",
      metadata: {
        schedule: "Mondays at 12:00 local time",
        repeaterCallsign: "N6GLA",
        invitation: "All amateur-radio operators are welcome",
        licensingHelp: "Free assistance is advertised",
        sourceSnapshot: "public website; not a live station monitor"
      }
    },
    {
      id: "external:ham:n6gla",
      label: "N6GLA · West LA VA repeater",
      kind: "amateur-radio-repeater",
      source,
      sourceUrl: "https://n9tpb.com/repeaters/r/rb%3A06-994",
      sourceRecordId: "N6GLA",
      lat: 34.06060,
      lon: -118.46300,
      role: "Open 70-centimeter FM repeater listing",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      precisionMeters: 100,
      transports: ["rf"],
      provenance: "Repeater directory listing; location and operating status require independent confirmation",
      metadata: {
        callsign: "N6GLA",
        site: "West Los Angeles VA Medical Center",
        outputMHz: 447.320,
        inputMHz: 442.320,
        offsetMHz: -5,
        toneHz: 103.5,
        mode: "analog FM",
        band: "70 cm",
        publishedUse: "RadioNet LA weekly wellness net",
        notLiveTelemetry: true
      }
    },
    {
      id: "external:ham:westside-amateur-radio-club",
      label: "Westside Amateur Radio Club",
      kind: "amateur-radio-community",
      source,
      sourceUrl: "https://qsl.net/w/wa6rc/",
      sourceRecordId: "westside-amateur-radio-club",
      lat: null,
      lon: null,
      role: "West Los Angeles amateur-radio club",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      provenance: "Official club website",
      metadata: {
        established: 1987,
        weeklyNets: [
          "Wednesday 20:00 local · 445.600 MHz, −5 MHz, PL 131.8",
          "Thursday 19:30 local · 449.700 MHz, −5 MHz, PL 131.8"
        ],
        monthlyBreakfast: "First Saturday, 08:00–09:30 local",
        meetingAddress: "Fromin's Deli, 1832 Wilshire Blvd, Santa Monica, CA 90403",
        communityRelationship: "Club website points veterans and supporters to RadioNet LA"
      }
    },
    {
      id: "external:ham:westside-club-breakfast",
      label: "WARC monthly breakfast · Fromin's",
      kind: "amateur-radio-meeting-location",
      source,
      sourceUrl: "https://qsl.net/w/wa6rc/",
      sourceRecordId: "fromins-monthly-breakfast",
      lat: null,
      lon: null,
      role: "Published club meeting location; not a repeater or radio station",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "scheduled-meeting-location",
      authorization: "not-authorized",
      provenance: "Westside Amateur Radio Club website",
      metadata: {
        venue: "Fromin's Deli",
        address: "1832 Wilshire Blvd, Santa Monica, CA 90403",
        schedule: "First Saturday of each month, 08:00–09:30 local"
      }
    }
  ];
  const links = [
    {
      id: "external:ham:radionet-n6gla",
      from: "external:ham:radionet-la",
      to: "external:ham:n6gla",
      kind: "published-repeater-use",
      source,
      sourceUrl: "https://www.radionet.vet/",
      evidence: "declared",
      state: "discovered",
      transport: "rf",
      availability: "directory-listed",
      metadata: { relationship: "RadioNet LA publishes N6GLA as its weekly net repeater; not a measured RF path" }
    },
    {
      id: "external:ham:warc-radionet",
      from: "external:ham:westside-amateur-radio-club",
      to: "external:ham:radionet-la",
      kind: "published-community-reference",
      source,
      sourceUrl: "https://qsl.net/w/wa6rc/",
      evidence: "declared",
      state: "discovered",
      transport: "unknown",
      metadata: { relationship: "Westside club website invites veterans and supporters to RadioNet LA" }
    },
    {
      id: "external:ham:warc-breakfast",
      from: "external:ham:westside-amateur-radio-club",
      to: "external:ham:westside-club-breakfast",
      kind: "published-meeting-location",
      source,
      sourceUrl: "https://qsl.net/w/wa6rc/",
      evidence: "declared",
      state: "discovered",
      transport: "unknown",
      metadata: { relationship: "Published monthly breakfast location; not an RF link" }
    }
  ];
  return { nodes, links, observations: [], retrievedAt: observedAt, source: RADIO_DIRECTORY_SOURCE };
}
