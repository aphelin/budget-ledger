import { CATEGORY_ICON_OPTIONS, type CategoryIconKey } from "./category-icons";

export type CategoryGroup = "expense" | "income";

export type CategoryTone =
  | "cat-tone-emerald"
  | "cat-tone-amber"
  | "cat-tone-apricot"
  | "cat-tone-sky"
  | "cat-tone-slate"
  | "cat-tone-honey"
  | "cat-tone-rose"
  | "cat-tone-cyan"
  | "cat-tone-coral"
  | "cat-tone-teal"
  | "cat-tone-forest"
  | "cat-tone-cobalt"
  | "cat-tone-mint";

export type CategoryMeta = {
  id: string;
  label: string;
  shortLabel: string;
  group: CategoryGroup;
  tone: CategoryTone;
  dotColor: string;
  icon: CategoryIconKey;
};

export type CategorySubItem = {
  id: string;
  label: string;
};

export type CategoryMainItem = {
  id: string;
  label: string;
  group: CategoryGroup;
  tone: CategoryTone;
  icon: CategoryIconKey;
  subcategories: CategorySubItem[];
};

export type CategoryTaxonomyResponse = {
  categories: CategoryMainItem[];
  is_custom: boolean;
};

export type ResolvedCategoryMeta = CategoryMeta & {
  mainId: string;
  mainLabel: string;
  isSubcategory: boolean;
};

export const TONE_DOT_COLOR: Record<CategoryTone, string> = {
  "cat-tone-emerald": "var(--cat-moss-bright, #4d7c0f)",
  "cat-tone-mint": "var(--cat-moss, #3f6e11)",
  "cat-tone-forest": "var(--cat-moss, #3f6e11)",
  "cat-tone-teal": "var(--cat-sage, #3d6b52)",
  "cat-tone-sky": "var(--cat-glacier, #2f5f73)",
  "cat-tone-cyan": "var(--cat-glacier-soft, #3b6978)",
  "cat-tone-cobalt": "var(--cat-glacier, #2f5f73)",
  "cat-tone-amber": "var(--cat-ochre, #b45309)",
  "cat-tone-honey": "var(--cat-honey, #9a5b13)",
  "cat-tone-apricot": "var(--cat-terracotta, #b84a1b)",
  "cat-tone-coral": "var(--cat-terracotta, #b84a1b)",
  "cat-tone-rose": "var(--cat-clay-rose, #b82545)",
  "cat-tone-slate": "var(--cat-stone, #444842)",
};

export const CATEGORY_TONE_OPTIONS: readonly {
  tone: CategoryTone;
  label: string;
  dotColor: string;
}[] = [
  { tone: "cat-tone-emerald", label: "Moss", dotColor: TONE_DOT_COLOR["cat-tone-emerald"] },
  { tone: "cat-tone-teal", label: "Sage", dotColor: TONE_DOT_COLOR["cat-tone-teal"] },
  { tone: "cat-tone-cyan", label: "Glacier", dotColor: TONE_DOT_COLOR["cat-tone-cyan"] },
  { tone: "cat-tone-sky", label: "Fjord", dotColor: TONE_DOT_COLOR["cat-tone-sky"] },
  { tone: "cat-tone-amber", label: "Ochre", dotColor: TONE_DOT_COLOR["cat-tone-amber"] },
  { tone: "cat-tone-honey", label: "Honey", dotColor: TONE_DOT_COLOR["cat-tone-honey"] },
  { tone: "cat-tone-apricot", label: "Terracotta", dotColor: TONE_DOT_COLOR["cat-tone-apricot"] },
  { tone: "cat-tone-rose", label: "Clay Rose", dotColor: TONE_DOT_COLOR["cat-tone-rose"] },
  { tone: "cat-tone-slate", label: "Stone", dotColor: TONE_DOT_COLOR["cat-tone-slate"] },
  { tone: "cat-tone-mint", label: "Meadow", dotColor: TONE_DOT_COLOR["cat-tone-mint"] },
];

const VALID_TONE_SET = new Set<string>(Object.keys(TONE_DOT_COLOR));
const VALID_ICON_SET = new Set<string>(CATEGORY_ICON_OPTIONS.map((item) => item.icon));

export const DEFAULT_CATEGORY_TAXONOMY: readonly CategoryMainItem[] = [
  {
    id: "food_dining",
    label: "Food & Dining",
    group: "expense",
    tone: "cat-tone-emerald",
    icon: "groceries",
    subcategories: [
      { id: "groceries", label: "Groceries" },
      { id: "dining", label: "Dining & Coffee" },
      { id: "takeout", label: "Takeout & Delivery" },
      { id: "bakery", label: "Bakery & Snacks" },
      { id: "drinks", label: "Bars & Drinks" },
    ],
  },
  {
    id: "housing_utilities",
    label: "Housing & Utilities",
    group: "expense",
    tone: "cat-tone-slate",
    icon: "housing",
    subcategories: [
      { id: "housing", label: "Housing & Rent" },
      { id: "utilities", label: "Utilities" },
      { id: "internet", label: "Internet & Phone" },
      { id: "maintenance", label: "Home Maintenance" },
      { id: "home_insurance", label: "Home Insurance" },
    ],
  },
  {
    id: "transport_auto",
    label: "Transport & Auto",
    group: "expense",
    tone: "cat-tone-amber",
    icon: "fuel",
    subcategories: [
      { id: "fuel", label: "Fuel & Gas" },
      { id: "transport", label: "Transit & Rideshare" },
      { id: "parking", label: "Parking & Tolls" },
      { id: "vehicle_service", label: "Auto Service & Care" },
      { id: "auto_insurance", label: "Auto Insurance" },
    ],
  },
  {
    id: "health_wellness",
    label: "Health & Wellness",
    group: "expense",
    tone: "cat-tone-rose",
    icon: "health",
    subcategories: [
      { id: "health", label: "Medical & Clinic" },
      { id: "pharmacy", label: "Pharmacy" },
      { id: "fitness", label: "Fitness & Gym" },
      { id: "dental_vision", label: "Dental & Vision" },
      { id: "wellness", label: "Personal Wellness" },
    ],
  },
  {
    id: "shopping_lifestyle",
    label: "Shopping & Lifestyle",
    group: "expense",
    tone: "cat-tone-cyan",
    icon: "shopping",
    subcategories: [
      { id: "shopping", label: "Shopping & Retail" },
      { id: "clothing", label: "Clothing & Apparel" },
      { id: "home_goods", label: "Home & Furniture" },
      { id: "gifts", label: "Gifts & Donations" },
      { id: "personal_care", label: "Personal Care" },
      { id: "pets", label: "Pets & Vet" },
    ],
  },
  {
    id: "tech_software",
    label: "Tech & Subscriptions",
    group: "expense",
    tone: "cat-tone-teal",
    icon: "software",
    subcategories: [
      { id: "software", label: "Software & SaaS" },
      { id: "hosting", label: "Cloud & Hosting" },
      { id: "hardware", label: "Hardware & Gear" },
      { id: "design", label: "Design & Creative" },
      { id: "ai_apis", label: "AI & APIs" },
      { id: "domains", label: "Domains & Security" },
    ],
  },
  {
    id: "travel_leisure",
    label: "Travel & Leisure",
    group: "expense",
    tone: "cat-tone-apricot",
    icon: "travel",
    subcategories: [
      { id: "travel", label: "Flights & Lodging" },
      { id: "entertainment", label: "Entertainment & Media" },
      { id: "streaming", label: "Streaming & Music" },
      { id: "events", label: "Events & Activities" },
      { id: "hobbies", label: "Books & Hobbies" },
    ],
  },
  {
    id: "business_ops",
    label: "Business & Finance",
    group: "expense",
    tone: "cat-tone-honey",
    icon: "services",
    subcategories: [
      { id: "services", label: "Professional Services" },
      { id: "supplies", label: "Office Supplies" },
      { id: "operations", label: "Operations & Admin" },
      { id: "education", label: "Education & Courses" },
      { id: "taxes_fees", label: "Taxes & Bank Fees" },
      { id: "marketing", label: "Marketing & Ads" },
    ],
  },
  {
    id: "income_revenue",
    label: "Income & Revenue",
    group: "income",
    tone: "cat-tone-mint",
    icon: "income",
    subcategories: [
      { id: "salary", label: "Salary & Payroll" },
      { id: "revenue", label: "Client Revenue" },
      { id: "freelance", label: "Freelance & Consulting" },
      { id: "dividends", label: "Dividends & Interest" },
      { id: "refund", label: "Refunds & Rebates" },
      { id: "income", label: "Other Income" },
    ],
  },
];

export const EXPENSE_CATEGORIES: readonly CategoryMeta[] = [
  {
    id: "groceries",
    label: "Groceries",
    shortLabel: "Groceries",
    group: "expense",
    tone: "cat-tone-emerald",
    dotColor: TONE_DOT_COLOR["cat-tone-emerald"],
    icon: "groceries",
  },
  {
    id: "fuel",
    label: "Fuel & Gas",
    shortLabel: "Fuel",
    group: "expense",
    tone: "cat-tone-amber",
    dotColor: TONE_DOT_COLOR["cat-tone-amber"],
    icon: "fuel",
  },
  {
    id: "dining",
    label: "Dining & Coffee",
    shortLabel: "Dining",
    group: "expense",
    tone: "cat-tone-emerald",
    dotColor: TONE_DOT_COLOR["cat-tone-emerald"],
    icon: "dining",
  },
  {
    id: "transport",
    label: "Transport",
    shortLabel: "Transport",
    group: "expense",
    tone: "cat-tone-amber",
    dotColor: TONE_DOT_COLOR["cat-tone-amber"],
    icon: "transport",
  },
  {
    id: "housing",
    label: "Housing & Rent",
    shortLabel: "Housing",
    group: "expense",
    tone: "cat-tone-slate",
    dotColor: TONE_DOT_COLOR["cat-tone-slate"],
    icon: "housing",
  },
  {
    id: "utilities",
    label: "Utilities",
    shortLabel: "Utilities",
    group: "expense",
    tone: "cat-tone-slate",
    dotColor: TONE_DOT_COLOR["cat-tone-slate"],
    icon: "utilities",
  },
  {
    id: "health",
    label: "Health",
    shortLabel: "Health",
    group: "expense",
    tone: "cat-tone-rose",
    dotColor: TONE_DOT_COLOR["cat-tone-rose"],
    icon: "health",
  },
  {
    id: "shopping",
    label: "Shopping",
    shortLabel: "Shopping",
    group: "expense",
    tone: "cat-tone-cyan",
    dotColor: TONE_DOT_COLOR["cat-tone-cyan"],
    icon: "shopping",
  },
  {
    id: "entertainment",
    label: "Entertainment",
    shortLabel: "Entertainment",
    group: "expense",
    tone: "cat-tone-apricot",
    dotColor: TONE_DOT_COLOR["cat-tone-apricot"],
    icon: "entertainment",
  },
  {
    id: "software",
    label: "Software",
    shortLabel: "Software",
    group: "expense",
    tone: "cat-tone-teal",
    dotColor: TONE_DOT_COLOR["cat-tone-teal"],
    icon: "software",
  },
  {
    id: "hosting",
    label: "Cloud & Hosting",
    shortLabel: "Hosting",
    group: "expense",
    tone: "cat-tone-teal",
    dotColor: TONE_DOT_COLOR["cat-tone-teal"],
    icon: "hosting",
  },
  {
    id: "design",
    label: "Design",
    shortLabel: "Design",
    group: "expense",
    tone: "cat-tone-teal",
    dotColor: TONE_DOT_COLOR["cat-tone-teal"],
    icon: "design",
  },
  {
    id: "travel",
    label: "Travel",
    shortLabel: "Travel",
    group: "expense",
    tone: "cat-tone-apricot",
    dotColor: TONE_DOT_COLOR["cat-tone-apricot"],
    icon: "travel",
  },
  {
    id: "education",
    label: "Education",
    shortLabel: "Education",
    group: "expense",
    tone: "cat-tone-honey",
    dotColor: TONE_DOT_COLOR["cat-tone-honey"],
    icon: "education",
  },
  {
    id: "supplies",
    label: "Supplies",
    shortLabel: "Supplies",
    group: "expense",
    tone: "cat-tone-honey",
    dotColor: TONE_DOT_COLOR["cat-tone-honey"],
    icon: "supplies",
  },
  {
    id: "services",
    label: "Services",
    shortLabel: "Services",
    group: "expense",
    tone: "cat-tone-honey",
    dotColor: TONE_DOT_COLOR["cat-tone-honey"],
    icon: "services",
  },
  {
    id: "hardware",
    label: "Hardware",
    shortLabel: "Hardware",
    group: "expense",
    tone: "cat-tone-teal",
    dotColor: TONE_DOT_COLOR["cat-tone-teal"],
    icon: "hardware",
  },
  {
    id: "operations",
    label: "Operations",
    shortLabel: "Operations",
    group: "expense",
    tone: "cat-tone-honey",
    dotColor: TONE_DOT_COLOR["cat-tone-honey"],
    icon: "operations",
  },
] as const;

export const INCOME_CATEGORIES: readonly CategoryMeta[] = [
  {
    id: "salary",
    label: "Salary",
    shortLabel: "Salary",
    group: "income",
    tone: "cat-tone-mint",
    dotColor: TONE_DOT_COLOR["cat-tone-mint"],
    icon: "income",
  },
  {
    id: "revenue",
    label: "Revenue",
    shortLabel: "Revenue",
    group: "income",
    tone: "cat-tone-mint",
    dotColor: TONE_DOT_COLOR["cat-tone-mint"],
    icon: "income",
  },
  {
    id: "freelance",
    label: "Freelance",
    shortLabel: "Freelance",
    group: "income",
    tone: "cat-tone-mint",
    dotColor: TONE_DOT_COLOR["cat-tone-mint"],
    icon: "income",
  },
  {
    id: "refund",
    label: "Refund",
    shortLabel: "Refund",
    group: "income",
    tone: "cat-tone-mint",
    dotColor: TONE_DOT_COLOR["cat-tone-mint"],
    icon: "income",
  },
  {
    id: "income",
    label: "Income",
    shortLabel: "Income",
    group: "income",
    tone: "cat-tone-mint",
    dotColor: TONE_DOT_COLOR["cat-tone-mint"],
    icon: "income",
  },
] as const;

export const ALL_CATEGORIES: readonly CategoryMeta[] = [
  ...EXPENSE_CATEGORIES,
  ...INCOME_CATEGORIES,
];

export const CATEGORY_IDS = [
  "groceries",
  "fuel",
  "dining",
  "transport",
  "housing",
  "utilities",
  "health",
  "shopping",
  "entertainment",
  "software",
  "hosting",
  "design",
  "travel",
  "education",
  "supplies",
  "services",
  "hardware",
  "operations",
  "salary",
  "revenue",
  "freelance",
  "refund",
  "income",
] as const;

export const POPULAR_BUDGET_CATEGORIES: readonly string[] = [
  "groceries",
  "fuel",
  "dining",
  "transport",
  "housing",
  "utilities",
  "health",
  "shopping",
  "entertainment",
  "software",
  "travel",
];

export const QUICK_EXPENSE_CATEGORY_IDS: readonly string[] = [
  "groceries",
  "fuel",
  "dining",
  "transport",
  "utilities",
  "health",
  "shopping",
  "software",
  "housing",
];

export const QUICK_INCOME_CATEGORY_IDS: readonly string[] = [
  "salary",
  "revenue",
  "freelance",
  "refund",
  "income",
];

const CATEGORY_MAP = new Map<string, CategoryMeta>(
  ALL_CATEGORIES.map((item) => [item.id, item]),
);

const SUBCATEGORY_ICON_MAP: Partial<Record<string, CategoryIconKey>> = {
  groceries: "groceries",
  dining: "dining",
  takeout: "dining",
  bakery: "coffee",
  drinks: "coffee",
  housing: "housing",
  utilities: "utilities",
  internet: "utilities",
  maintenance: "housing",
  home_insurance: "insurance",
  fuel: "fuel",
  transport: "transport",
  parking: "transport",
  vehicle_service: "transport",
  auto_insurance: "insurance",
  health: "health",
  pharmacy: "health",
  fitness: "fitness",
  dental_vision: "health",
  wellness: "fitness",
  shopping: "shopping",
  clothing: "shopping",
  home_goods: "shopping",
  gifts: "gifts",
  personal_care: "shopping",
  pets: "pets",
  software: "software",
  hosting: "hosting",
  hardware: "hardware",
  design: "design",
  ai_apis: "software",
  domains: "hosting",
  travel: "travel",
  entertainment: "entertainment",
  streaming: "subscriptions",
  events: "entertainment",
  hobbies: "education",
  services: "services",
  supplies: "supplies",
  operations: "operations",
  education: "education",
  taxes_fees: "taxes",
  marketing: "marketing",
  salary: "income",
  revenue: "income",
  freelance: "income",
  dividends: "income",
  refund: "income",
  income: "income",
};

const ALIAS_MAP: Record<string, string> = {
  grocery: "groceries",
  supermarket: "groceries",
  food: "groceries",
  gas: "fuel",
  petrol: "fuel",
  diesel: "fuel",
  "fuel & gas": "fuel",
  restaurant: "dining",
  coffee: "dining",
  cafe: "dining",
  "dining & coffee": "dining",
  transit: "transport",
  commute: "transport",
  taxi: "transport",
  rent: "housing",
  mortgage: "housing",
  "housing & rent": "housing",
  "home maintenance": "maintenance",
  repairs: "maintenance",
  insurance: "home_insurance",
  "home insurance": "home_insurance",
  "auto insurance": "auto_insurance",
  "car insurance": "auto_insurance",
  utility: "utilities",
  telecom: "internet",
  medical: "health",
  healthcare: "health",
  retail: "shopping",
  media: "entertainment",
  saas: "software",
  subscriptions: "software",
  cloud: "hosting",
  infrastructure: "hosting",
  "cloud & hosting": "hosting",
  creative: "design",
  flights: "travel",
  lodging: "travel",
  learning: "education",
  books: "education",
  office: "supplies",
  "office supplies": "supplies",
  consulting: "services",
  professional: "services",
  equipment: "hardware",
  ops: "operations",
  payroll: "salary",
  wages: "salary",
  sales: "revenue",
  reimbursement: "refund",
  taxes: "taxes_fees",
  fees: "taxes_fees",
};

function formatTitleCase(text: string): string {
  return text
    .trim()
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

export function slugifyCategoryId(raw: string): string {
  return raw
    .trim()
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 48);
}

export function resolveTaxonomy(
  custom?: readonly CategoryMainItem[] | null,
): CategoryMainItem[] {
  const source = custom && custom.length > 0 ? custom : DEFAULT_CATEGORY_TAXONOMY;
  const seenMainIds = new Set<string>();
  const resolved: CategoryMainItem[] = [];

  for (const item of source) {
    const id = slugifyCategoryId(item.id || item.label);
    const label = (item.label ?? "").trim() || formatTitleCase(id);
    if (!id || seenMainIds.has(id)) continue;
    seenMainIds.add(id);

    const group: CategoryGroup = item.group === "income" ? "income" : "expense";
    const tone: CategoryTone = VALID_TONE_SET.has(item.tone)
      ? item.tone
      : group === "income"
        ? "cat-tone-mint"
        : "cat-tone-slate";
    const icon: CategoryIconKey = VALID_ICON_SET.has(item.icon)
      ? item.icon
      : group === "income"
        ? "income"
        : "default";

    const seenSubIds = new Set<string>();
    const subcategories: CategorySubItem[] = [];
    for (const sub of item.subcategories ?? []) {
      const subId = slugifyCategoryId(sub.id || sub.label);
      const subLabel = (sub.label ?? "").trim() || formatTitleCase(subId);
      if (!subId || seenSubIds.has(subId)) continue;
      seenSubIds.add(subId);
      subcategories.push({ id: subId, label: subLabel });
    }

    resolved.push({ id, label, group, tone, icon, subcategories });
  }

  return resolved.length > 0
    ? resolved
    : DEFAULT_CATEGORY_TAXONOMY.map((item) => ({
        ...item,
        subcategories: item.subcategories.map((sub) => ({ ...sub })),
      }));
}

function findInTaxonomy(
  needle: string,
  taxonomy: readonly CategoryMainItem[],
  direction?: "income" | "expense" | null,
): { main: CategoryMainItem; sub: CategorySubItem | null } | null {
  const slugNeedle = slugifyCategoryId(needle);
  const ordered =
    direction === "income" || direction === "expense"
      ? [
          ...taxonomy.filter((item) => item.group === direction),
          ...taxonomy.filter((item) => item.group !== direction),
        ]
      : taxonomy;

  for (const main of ordered) {
    if (
      main.id.toLowerCase() === needle ||
      main.label.toLowerCase() === needle ||
      (slugNeedle && main.id.toLowerCase() === slugNeedle)
    ) {
      return { main, sub: null };
    }
    for (const sub of main.subcategories) {
      if (
        sub.id.toLowerCase() === needle ||
        sub.label.toLowerCase() === needle ||
        (slugNeedle && sub.id.toLowerCase() === slugNeedle)
      ) {
        return { main, sub };
      }
    }
  }
  return null;
}

function inferHeuristicCanonicalId(normalized: string): string | null {
  if (normalized.includes("grocer") || normalized.includes("market")) return "groceries";
  if (normalized.includes("fuel") || normalized.includes("petrol") || normalized.includes("gas")) {
    return "fuel";
  }
  if (normalized.includes("din") || normalized.includes("coffee") || normalized.includes("restaurant")) {
    return "dining";
  }
  if (normalized.includes("food")) return "groceries";
  if (normalized.includes("mainten") || normalized.includes("repair")) return "maintenance";
  if (normalized.includes("auto") && normalized.includes("insur")) return "auto_insurance";
  if (normalized.includes("insur")) return "home_insurance";
  if (normalized.includes("book") || normalized.includes("educat") || normalized.includes("course")) {
    return "education";
  }
  if (normalized.includes("cloud") || normalized.includes("host") || normalized.includes("server")) {
    return "hosting";
  }
  if (normalized.includes("design") || normalized.includes("creative")) return "design";
  if (normalized.includes("soft") || normalized.includes("saas") || normalized.includes("tool")) {
    return "software";
  }
  if (normalized.includes("travel") || normalized.includes("flight") || normalized.includes("hotel")) {
    return "travel";
  }
  if (normalized.includes("util") || normalized.includes("power") || normalized.includes("electric")) {
    return "utilities";
  }
  if (normalized.includes("health") || normalized.includes("med") || normalized.includes("pharm")) {
    return "health";
  }
  return null;
}

export function getMainCategoryFor(
  category: string | null | undefined,
  direction?: "income" | "expense" | null,
  taxonomy?: readonly CategoryMainItem[] | null,
): CategoryMainItem | null {
  const raw = (category ?? "").trim();
  const normalized = raw.toLowerCase();
  if (!normalized) return null;

  const list = resolveTaxonomy(taxonomy);
  const direct = findInTaxonomy(normalized, list, direction);
  if (direct) return direct.main;

  const aliasedId = ALIAS_MAP[normalized];
  if (aliasedId) {
    const aliased = findInTaxonomy(aliasedId, list, direction);
    if (aliased) return aliased.main;
  }

  const heuristicId = inferHeuristicCanonicalId(normalized);
  if (heuristicId) {
    const heuristic = findInTaxonomy(heuristicId, list, direction);
    if (heuristic) return heuristic.main;
  }

  return null;
}

function toResolvedMeta(
  main: CategoryMainItem,
  sub: CategorySubItem | null,
): ResolvedCategoryMeta {
  const dotColor = TONE_DOT_COLOR[main.tone] ?? "var(--cat-stone-warm, #5c574f)";
  if (sub) {
    const canonical = CATEGORY_MAP.get(sub.id);
    return {
      id: sub.id,
      label: sub.label,
      shortLabel: canonical?.shortLabel ?? sub.label,
      group: main.group,
      tone: main.tone,
      dotColor,
      icon: SUBCATEGORY_ICON_MAP[sub.id] ?? canonical?.icon ?? main.icon,
      mainId: main.id,
      mainLabel: main.label,
      isSubcategory: true,
    };
  }
  return {
    id: main.id,
    label: main.label,
    shortLabel: main.label,
    group: main.group,
    tone: main.tone,
    dotColor,
    icon: main.icon,
    mainId: main.id,
    mainLabel: main.label,
    isSubcategory: false,
  };
}

export function getCategoryMeta(
  category: string | null | undefined,
  direction?: "income" | "expense" | null,
  taxonomy?: readonly CategoryMainItem[] | null,
): ResolvedCategoryMeta {
  const raw = (category ?? "").trim();
  const normalized = raw.toLowerCase();
  const list = resolveTaxonomy(taxonomy);

  if (!normalized) {
    if (direction === "income") {
      const incomeHit = findInTaxonomy("income", list, "income");
      if (incomeHit) return toResolvedMeta(incomeHit.main, incomeHit.sub);
      const fallbackIncome = CATEGORY_MAP.get("income")!;
      return {
        ...fallbackIncome,
        mainId: "income_revenue",
        mainLabel: "Income & Revenue",
        isSubcategory: true,
      };
    }
    return {
      id: "general",
      label: "General",
      shortLabel: "General",
      group: "expense",
      tone: "cat-tone-slate",
      dotColor: "var(--cat-stone-warm, #5c574f)",
      icon: "default",
      mainId: "general",
      mainLabel: "General",
      isSubcategory: false,
    };
  }

  const direct = findInTaxonomy(normalized, list, direction);
  if (direct) {
    return toResolvedMeta(direct.main, direct.sub);
  }

  const aliasedId = ALIAS_MAP[normalized];
  if (aliasedId) {
    const aliasedHit = findInTaxonomy(aliasedId, list, direction);
    if (aliasedHit) return toResolvedMeta(aliasedHit.main, aliasedHit.sub);
    const canonicalAlias = CATEGORY_MAP.get(aliasedId);
    if (canonicalAlias) {
      return {
        ...canonicalAlias,
        mainId: canonicalAlias.id,
        mainLabel: canonicalAlias.label,
        isSubcategory: false,
      };
    }
  }

  const canonical = CATEGORY_MAP.get(normalized);
  if (canonical) {
    return {
      ...canonical,
      mainId: canonical.id,
      mainLabel: canonical.label,
      isSubcategory: false,
    };
  }

  if (direction === "income") {
    const label = formatTitleCase(raw);
    const incomeMain = list.find((item) => item.group === "income");
    const tone = incomeMain?.tone ?? "cat-tone-mint";
    return {
      id: normalized,
      label,
      shortLabel: label,
      group: "income",
      tone,
      dotColor: TONE_DOT_COLOR[tone],
      icon: incomeMain?.icon ?? "income",
      mainId: incomeMain?.id ?? "income_revenue",
      mainLabel: incomeMain?.label ?? "Income & Revenue",
      isSubcategory: false,
    };
  }

  const heuristicId = inferHeuristicCanonicalId(normalized);
  if (heuristicId) {
    const heuristicHit = findInTaxonomy(heuristicId, list, direction);
    const label = formatTitleCase(raw);
    if (heuristicHit) {
      const resolved = toResolvedMeta(heuristicHit.main, heuristicHit.sub);
      return {
        ...resolved,
        id: normalized,
        label,
        shortLabel: label,
      };
    }
    const canonicalHeuristic = CATEGORY_MAP.get(heuristicId);
    if (canonicalHeuristic) {
      return {
        ...canonicalHeuristic,
        id: normalized,
        label,
        shortLabel: label,
        mainId: canonicalHeuristic.id,
        mainLabel: canonicalHeuristic.label,
        isSubcategory: false,
      };
    }
  }

  const label = formatTitleCase(raw);
  return {
    id: normalized,
    label,
    shortLabel: label,
    group: "expense",
    tone: "cat-tone-slate",
    dotColor: "var(--cat-stone-warm, #5c574f)",
    icon: "default",
    mainId: "general",
    mainLabel: "General",
    isSubcategory: false,
  };
}

type CategoryRule = {
  category: string;
  patterns: readonly RegExp[];
};

const INCOME_RULES: readonly CategoryRule[] = [
  {
    category: "refund",
    patterns: [/\b(refund|reimburse|reimbursement|cashback|chargeback|credit note|rebate)\b/i],
  },
  {
    category: "salary",
    patterns: [/\b(salary|payroll|paycheck|wages|stipend|direct deposit|employer|payday)\b/i],
  },
  {
    category: "freelance",
    patterns: [/\b(freelance|upwork|fiverr|toptal|gig|contract work|side project)\b/i],
  },
  {
    category: "revenue",
    patterns: [
      /\b(revenue|retainer|client|invoice|stripe payout|payout|sales|consulting|project fee|royalty|commission|milestone)\b/i,
    ],
  },
  {
    category: "income",
    patterns: [/\b(income|dividend|interest|bonus|grant|allowance|distribution)\b/i],
  },
];

const EXPENSE_RULES: readonly CategoryRule[] = [
  // Specific multi-word or disambiguating rules first
  {
    category: "dining",
    patterns: [
      /\b(uber\s*eats|doordash|deliveroo|glovo|wolt|grubhub|just\s*eat|postmates)\b/i,
      /\b(starbucks|costa coffee|blue bottle|dunkin|mcdonald|burger king|kfc|chipotle|domino|pizza hut|nando|pret a manger|wendy|taco bell)\b/i,
      /\b(restaurant|cafe|coffee|espresso|bistro|sushi|ramen|pizza|burger|diner|lunch|dinner|breakfast|takeout|takeaway|bakery cafe|pub|bar)\b/i,
    ],
  },
  {
    category: "utilities",
    patterns: [
      /\b(gas bill|natural gas|water bill|electric bill|electricity|power bill|heating bill|utility|utilities)\b/i,
      /\b(comcast|xfinity|at&t|verizon|t-mobile|vodafone|telefonica|virgin media|magti|silknet|broadband|fiber|internet bill|mobile plan|cell phone|telecom|sewer|trash)\b/i,
    ],
  },
  {
    category: "fuel",
    patterns: [
      /\b(shell|bp|exxon|mobil|chevron|texaco|totalenergies|esso|lukoil|gulf|rompetrol|socar|wissol(?:i)?|circle\s*k|aral|repsol|q8)\b/i,
      /\b(fuel|petrol(?:eum)?|gasoline|diesel|benzin|fuel station|petrol station|gas station|filling station|ev charging|supercharger|ionity|chargepoint|refuel)\b/i,
    ],
  },
  {
    category: "groceries",
    patterns: [
      /\b(carrefour|lidl|aldi|tesco|sainsbury|waitrose|walmart|costco|kroger|whole foods|trader joe|safeway|publix|spar|rewe|edeka|kaufland|auchan|monoprix|mercadona|albert heijn|woolworths|coles|agrohub|goodwill|fresco|nikora)\b/i,
      /\b(groceries|grocery|supermarket|hypermarket|produce|butcher|greengrocer|fresh food|bakery|food market)\b/i,
    ],
  },
  {
    category: "hosting",
    patterns: [
      /\b(amazon web services|aws|google cloud|gcp|azure|hetzner|digitalocean|cloudflare|vercel|netlify|render\.com|railway|fly\.io|heroku|linode|ovh|vultr|supabase|planetscale|neon|mongodb atlas|godaddy|namecheap)\b/i,
      /\b(hosting|cloud server|vps|domain renewal|dns|cdn|cluster|database hosting|compute)\b/i,
    ],
  },
  {
    category: "entertainment",
    patterns: [
      /\b(netflix|spotify|disney\+?|hulu|hbo|apple tv|prime video|youtube premium|steam|playstation|xbox|nintendo|twitch|ticketmaster|eventbrite)\b/i,
      /\b(cinema|movie|theater|theatre|concert|museum|bowling|gaming|video game|festival|show ticket)\b/i,
    ],
  },
  {
    category: "software",
    patterns: [
      /\b(figma|notion|slack|linear|github|gitlab|jira|atlassian|openai|chatgpt|anthropic|claude|cursor|adobe|microsoft 365|office 365|google workspace|zoom|dropbox|1password|bitwarden|datadog|sentry|posthog|intercom|hubspot|salesforce|mailchimp|miro|loom|calendly|airtable|zapier|jetbrains)\b/i,
      /\b(software|saas|subscription|license|app store|workspace seat)\b/i,
    ],
  },
  {
    category: "transport",
    patterns: [
      /\b(uber|lyft|bolt|grab|free now|yandex go|amtrak|eurostar|sncf|db bahn|lime|tier)\b/i,
      /\b(taxi|cab|metro|subway|bus ticket|tram|train|rail|parking|toll|transit|commuter|scooter|car wash|auto repair|mechanic)\b/i,
    ],
  },
  {
    category: "housing",
    patterns: [
      /\b(rent|landlord|mortgage|property management|apartment|hoa|lease|condo fee|tenancy|housing)\b/i,
    ],
  },
  {
    category: "travel",
    patterns: [
      /\b(airbnb|booking\.com|expedia|hotels\.com|marriott|hilton|hyatt|delta|united airlines|american airlines|lufthansa|british airways|ryanair|easyjet|wizz air|turkish airlines|emirates|qatar airways|air france|klm)\b/i,
      /\b(flight|airline|hotel|hostel|resort|luggage|airport|travel|boarding pass|airfare)\b/i,
    ],
  },
  {
    category: "health",
    patterns: [
      /\b(pharmacy|cvs|walgreens|boots|aversi|psp|gpc|hospital|clinic|doctor|dentist|dental|optician|therapy|therapist|medical|health insurance|prescription|medicine|lab test|wellness)\b/i,
      /\b(gym|fitness|equinox|planet fitness|peloton|yoga|pilates|swimming pool)\b/i,
    ],
  },
  {
    category: "hardware",
    patterns: [
      /\b(apple store|macbook|iphone|ipad|dell|lenovo|thinkpad|asus|logitech|keychron|b&h photo)\b/i,
      /\b(laptop|monitor|keyboard|mouse|desktop|webcam|microphone|headphones|ssd|adapter|charger|hardware|workstation)\b/i,
    ],
  },
  {
    category: "design",
    patterns: [
      /\b(dribbble|behance|shutterstock|getty images|unsplash|framer|webflow|canva|sketch)\b/i,
      /\b(typeface|font license|stock photo|brand identity|logo design|ui kit|icon set|typography|design studio|print shop)\b/i,
    ],
  },
  {
    category: "education",
    patterns: [
      /\b(coursera|udemy|edx|skillshare|masterclass|duolingo|brilliant|o'reilly|pluralsight|kindle|audible)\b/i,
      /\b(university|college|tuition|course|workshop|textbook|bootcamp|certification|exam fee|training|seminar|school)\b/i,
    ],
  },
  {
    category: "shopping",
    patterns: [
      /\b(amazon|ebay|etsy|ikea|zara|h&m|uniqlo|nike|adidas|asos|zalando|sephora|nordstrom|macy|best buy|decathlon|leroy merlin|home depot|target)\b/i,
      /\b(clothing|apparel|shoes|furniture|retail|department store|shopping|home goods)\b/i,
    ],
  },
  {
    category: "supplies",
    patterns: [
      /\b(staples|office depot|office supplies|stationery|toner|printer ink|notebook|packaging|shipping boxes|cleaning supplies|supplies)\b/i,
    ],
  },
  {
    category: "maintenance",
    patterns: [
      /\b(home maintenance|maintenance|plumber|electrician|handyman|appliance repair|hvac)\b/i,
    ],
  },
  {
    category: "auto_insurance",
    patterns: [/\b(auto insurance|car insurance|vehicle insurance|geico|progressive|allstate)\b/i],
  },
  {
    category: "home_insurance",
    patterns: [/\b(home insurance|renters insurance|property insurance|homeowners insurance|insurance)\b/i],
  },
  {
    category: "services",
    patterns: [
      /\b(fedex|ups|dhl|usps|courier|postal|shipping)\b/i,
      /\b(accountant|accounting|bookkeeping|lawyer|legal|attorney|notary|consultant|consulting|agency|contractor|cleaning service|advisory|audit|tax prep)\b/i,
    ],
  },
  {
    category: "operations",
    patterns: [
      /\b(coworking|wework|regus|bank fee|wire fee|transfer fee|fx fee|permit|registration|compliance|filing fee|operations|overhead)\b/i,
    ],
  },
];

export function inferClientCategory(
  counterparty: string,
  description: string,
  direction: "income" | "expense" | "",
): string | null {
  const text = `${counterparty} ${description}`.trim();
  if (!text) return null;

  if (direction === "income") {
    for (const rule of INCOME_RULES) {
      if (rule.patterns.some((pattern) => pattern.test(text))) {
        return rule.category;
      }
    }
    return null;
  }

  for (const rule of EXPENSE_RULES) {
    if (rule.patterns.some((pattern) => pattern.test(text))) {
      return rule.category;
    }
  }

  if (direction === "") {
    for (const rule of INCOME_RULES) {
      if (rule.patterns.some((pattern) => pattern.test(text))) {
        return rule.category;
      }
    }
  }

  return null;
}
