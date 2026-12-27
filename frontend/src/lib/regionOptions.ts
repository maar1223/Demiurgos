/**
 * Region selector options for the locale form.
 *
 * The form persists an optional ISO 3166-1 alpha-2 region code (the backend
 * stores an uppercase alphanumeric token). A curated source list is shown as a
 * select so users cannot type arbitrary values; labels are localized with the
 * browser's `Intl.DisplayNames` and fall back to the bare code when the
 * runtime lacks display names. Any legacy/stored code not in the source list is
 * injected so it stays selectable instead of being silently dropped (same
 * contract as the timezone select).
 */
export const REGION_CODES: readonly string[] = [
  "AD", "AE", "AF", "AG", "AI", "AL", "AM", "AO", "AQ", "AR", "AS", "AT", "AU", "AW", "AX", "AZ",
  "BA", "BB", "BD", "BE", "BF", "BG", "BH", "BI", "BJ", "BL", "BM", "BN", "BO", "BQ", "BR", "BS",
  "BT", "BV", "BW", "BY", "BZ", "CA", "CC", "CD", "CF", "CG", "CH", "CI", "CK", "CL", "CM", "CN",
  "CO", "CR", "CU", "CV", "CW", "CX", "CY", "CZ", "DE", "DJ", "DK", "DM", "DO", "DZ", "EC", "EE",
  "EG", "EH", "ER", "ES", "ET", "FI", "FJ", "FK", "FM", "FO", "FR", "GA", "GB", "GD", "GE", "GF",
  "GG", "GH", "GI", "GL", "GM", "GN", "GP", "GQ", "GR", "GS", "GT", "GU", "GW", "GY", "HK", "HM",
  "HN", "HR", "HT", "HU", "ID", "IE", "IL", "IM", "IN", "IO", "IQ", "IR", "IS", "IT", "JE", "JM",
  "JO", "JP", "KE", "KG", "KH", "KI", "KM", "KN", "KP", "KR", "KW", "KY", "KZ", "LA", "LB", "LC",
  "LI", "LK", "LR", "LS", "LT", "LU", "LV", "LY", "MA", "MC", "MD", "ME", "MF", "MG", "MH", "MK",
  "ML", "MM", "MN", "MO", "MP", "MQ", "MR", "MS", "MT", "MU", "MV", "MW", "MX", "MY", "MZ", "NA",
  "NC", "NE", "NF", "NG", "NI", "NL", "NO", "NP", "NR", "NU", "NZ", "OM", "PA", "PE", "PF", "PG",
  "PH", "PK", "PL", "PM", "PN", "PR", "PS", "PT", "PW", "PY", "QA", "RE", "RO", "RS", "RU", "RW",
  "SA", "SB", "SC", "SD", "SE", "SG", "SH", "SI", "SJ", "SK", "SL", "SM", "SN", "SO", "SR", "SS",
  "ST", "SV", "SX", "SY", "SZ", "TC", "TD", "TF", "TG", "TH", "TJ", "TK", "TL", "TM", "TN", "TO",
  "TR", "TT", "TV", "TW", "TZ", "UA", "UG", "UM", "US", "UY", "UZ", "VA", "VC", "VE", "VG", "VI",
  "VN", "VU", "WF", "WS", "YE", "YT", "ZA", "ZM", "ZW",
];

interface DisplayNamesLike {
  of: (code: string) => string | undefined;
}

function makeDisplayNames(locale: string): DisplayNamesLike | null {
  const Ctor = (Intl as unknown as {
    DisplayNames?: new (
      locales: string[],
      options: { type: "region" },
    ) => DisplayNamesLike;
  }).DisplayNames;
  if (typeof Ctor !== "function") return null;
  try {
    return new Ctor([locale], { type: "region" });
  } catch {
    return null;
  }
}

export function regionLabel(code: string, locale: string): string {
  const names = makeDisplayNames(locale);
  if (!names) return code;
  try {
    const name = names.of(code);
    if (name && name.toUpperCase() !== code) return `${name} (${code})`;
  } catch {
    // Unknown/legacy code: keep the raw value visible.
  }
  return code;
}

export interface RegionOption {
  value: string;
  label: string;
}

/**
 * Builds the sorted `<option>` list, preserving a stored value that is not in
 * the ISO source list. The empty value represents "no region".
 */
export function buildRegionOptions(current: string, locale: string): RegionOption[] {
  const codes = new Set(REGION_CODES);
  const stored = current.trim().toUpperCase();
  if (stored && stored !== "__none__") codes.add(stored);
  return [...codes]
    .map((value) => ({ value, label: regionLabel(value, locale) }))
    .sort((a, b) => a.label.localeCompare(b.label, locale));
}
