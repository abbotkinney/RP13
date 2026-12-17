// Curated public directory records for West Los Angeles amateur-radio communities.
// These are discovery seeds, not live RF observations, LWeb members, or relay permissions.
export const RADIO_DIRECTORY_SOURCE = Object.freeze({
  id: "la-amateur-radio-directory",
  label: "Los Angeles amateur-radio community directory",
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
      id: "external:ham:kf6yqv-10",
      label: "KF6YQV-10 · 433.775 MHz LoRa APRS iGate",
      kind: "amateur-radio-lora-igate",
      source,
      sourceUrl: "https://uu.aprs.fi/info/a/KF6YQV-10",
      sourceRecordId: "KF6YQV-10",
      lat: 34.26,
      lon: -118.59,
      role: "Public APRS-IS listing for a LoRa APRS iGate near Chatsworth",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "stale-directory-observation",
      authorization: "not-authorized",
      precisionMeters: 150,
      transports: ["rf", "internet"],
      provenance: "APRS-IS station page; this is a stale public observation, not a live receiver check",
      metadata: {
        callsign: "KF6YQV-10",
        frequencyMHz: 433.775,
        bandwidthKHz: 125,
        spreadingFactor: 7,
        codingRate: 6,
        mode: "LoRa APRS",
        device: "ESP32 LoRa iGate (station-page description)",
        lastPositionAt: "2026-10-24T18:36:09Z",
        lastDirectHeardAt: "2026-06-09T03:10:10Z",
        lastPositionAgeDaysAtBuild: Math.floor((now / 1000 - Date.UTC(2026, 9, 24, 18, 36, 9) / 1000) / 86400),
        lastPath: "KF6YQV-10>APLRG1 via TCPIP*,qAC,T2LANE",
        status: "stale; confirm current activity and operator permission before integration",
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
        arrlAffiliationDate: "1986-08-23",
        reportedMembers: 15,
        annualReportDate: "2026-04-17",
        arrlDirectoryUrl: "https://www.arrl.org/Groups/view/westside-amateur-radio-club",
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
    },
    {
      id: "external:ham:w6trw",
      label: "W6TRW Amateur Radio Club",
      kind: "amateur-radio-community",
      source,
      sourceUrl: "https://www.arrl.org/Groups/view/trw-arc",
      sourceRecordId: "W6TRW",
      lat: null,
      lon: null,
      role: "ARRL-affiliated South Bay club with satellite and packet interests",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      provenance: "ARRL club directory; annual report dated 2025-03-17",
      metadata: {
        arrlAffiliationDate: "1971-02-27",
        reportedMembers: 95,
        annualReportDate: "2025-03-17",
        meeting: "Second Tuesday monthly, 17:30; Zoom and One Space Park, Redondo Beach",
        specialties: ["digital modes", "public service", "repeaters", "VHF/UHF", "satellite", "packet"],
        services: ["entry-level license classes", "license test sessions", "mentor", "repeater"],
        swapMeet: "Last Saturday monthly, 07:00–11:30, Redondo Beach"
      }
    },
    {
      id: "external:ham:la-arc-w6pch",
      label: "Los Angeles Amateur Radio Club · W6PCH",
      kind: "amateur-radio-community",
      source,
      sourceUrl: "https://www.arrl.org/Groups/view/los-angeles-amateur-radio-club-1/type%3Aclub",
      sourceRecordId: "W6PCH",
      lat: null,
      lon: null,
      role: "ARRL-affiliated Los Angeles club with licensing and mentoring",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      provenance: "ARRL club directory; annual report dated 2026-09-06",
      metadata: {
        arrlAffiliationDate: "1979-01-23",
        reportedMembers: 37,
        annualReportDate: "2026-09-06",
        meeting: "First Sunday monthly, 14:00 Pacific, via Zoom",
        specialties: ["digital modes", "public service", "repeaters", "VHF/UHF"],
        services: ["entry-level license classes", "general license classes", "license test sessions", "mentor", "repeater"]
      }
    },
    {
      id: "external:ham:valbarc-ac6va",
      label: "VALBARC · Veterans Administration Long Beach ARC",
      kind: "veteran-amateur-radio-community",
      source,
      sourceUrl: "https://valbarc.org/",
      sourceRecordId: "AC6VA",
      lat: null,
      lon: null,
      role: "Veteran-centered amateur-radio club at the Long Beach VA",
      observedAt,
      evidence: "declared",
      memory: "encounter",
      trust: "public-directory",
      availability: "directory-listed",
      authorization: "not-authorized",
      provenance: "Official VALBARC website",
      metadata: {
        reportedMembersApprox: 30,
        memberCountType: "approximate; club website statement",
        eligibleCommunity: ["veterans", "VA employees", "VA volunteers", "family members"],
        monthlyMeeting: "First Saturday, 11:00, Long Beach VA campus ham-radio trailer",
        weeklyNet: "Wednesday 18:30 local, 146.790 MHz, PL 103.5 Hz, −600 kHz offset",
        visitorsWelcome: true,
        purpose: "Hospital emergency communications and amateur-radio community"
      }
    },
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
