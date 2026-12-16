"use client";

import { useId, useMemo, useState, type FormEvent, type KeyboardEvent as ReactKeyboardEvent } from "react";

import {
  CATEGORY_ICON_OPTIONS,
  CATEGORY_TONE_OPTIONS,
  CategoryIcon,
  TONE_DOT_COLOR,
  resolveTaxonomy,
  slugifyCategoryId,
  type CategoryGroup,
  type CategoryIconKey,
  type CategoryMainItem,
  type CategorySubItem,
  type CategoryTone,
} from "@/lib/categories";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import { errorMessage, type AuthUser } from "@/lib/ledger";
import { CheckCircleIcon, EditPencilIcon } from "./nav-icons";
import { ThemeToggle } from "./theme-toggle";
import { useToast, type ToastOptions } from "./toast";
import { useAnimatedPresence } from "./use-animated-presence";

export type SettingsPanelProps = {
  taxonomy: CategoryMainItem[];
  isCustom: boolean;
  /** Saving replaces the stored taxonomy, so edits stay locked until it has loaded. */
  taxonomyLoaded: boolean;
  currency: string;
  authUser?: AuthUser | null;
  onSaveTaxonomy: (categories: CategoryMainItem[]) => Promise<void>;
  onResetTaxonomy: () => Promise<void>;
};

type GroupFilter = "all" | "expense" | "income";

type StatusNotice = {
  kind: "success" | "error";
  text: string;
};

const GROUP_OPTIONS: GlassSelectOption[] = [
  {
    value: "expense",
    label: "Expense",
    dotColor: "var(--dot-rose, #be123c)",
    hint: "Spending & outflow category",
  },
  {
    value: "income",
    label: "Income",
    dotColor: "var(--dot-moss, #4d7c0f)",
    hint: "Revenue & inflow category",
  },
];

function collectAllIds(categories: readonly CategoryMainItem[]): Set<string> {
  const ids = new Set<string>();
  for (const main of categories) {
    ids.add(main.id);
    for (const sub of main.subcategories) {
      ids.add(sub.id);
    }
  }
  return ids;
}

function makeUniqueSlug(baseSlug: string, used: Set<string>, prefix?: string): string {
  const cleanBase = baseSlug || "category";
  if (!used.has(cleanBase)) {
    used.add(cleanBase);
    return cleanBase;
  }
  if (prefix) {
    const prefixed = `${prefix}_${cleanBase}`.slice(0, 48).replace(/_+$/, "");
    if (prefixed && !used.has(prefixed)) {
      used.add(prefixed);
      return prefixed;
    }
  }
  for (let n = 2; n < 200; n += 1) {
    const suffix = `_${n}`;
    const candidate = cleanBase.slice(0, 48 - suffix.length) + suffix;
    if (!used.has(candidate)) {
      used.add(candidate);
      return candidate;
    }
  }
  const fallback = `${cleanBase.slice(0, 36)}_${Date.now().toString(36).slice(-6)}`;
  used.add(fallback);
  return fallback;
}

export function SettingsPanel({
  taxonomy,
  isCustom,
  taxonomyLoaded,
  currency,
  authUser = null,
  onSaveTaxonomy,
  onResetTaxonomy,
}: SettingsPanelProps) {
  const { toast } = useToast();
  const createNameId = useId();
  const createGroupId = useId();
  const createSubsId = useId();
  const searchId = useId();

  const categories = useMemo(() => resolveTaxonomy(taxonomy), [taxonomy]);

  const [groupFilter, setGroupFilter] = useState<GroupFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const locked = saving || !taxonomyLoaded;
  const [notice, setNotice] = useState<StatusNotice | null>(null);

  // Create main category form state
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [newGroup, setNewGroup] = useState<CategoryGroup>("expense");
  const [newTone, setNewTone] = useState<CategoryTone>("cat-tone-emerald");
  const [newIcon, setNewIcon] = useState<CategoryIconKey>("shopping");
  const [newInitialSubs, setNewInitialSubs] = useState("");
  const createPresence = useAnimatedPresence(showCreateForm, 170);

  // Inline edit main category state
  const [editingMainId, setEditingMainId] = useState<string | null>(null);
  const [editLabel, setEditLabel] = useState("");
  const [editTone, setEditTone] = useState<CategoryTone>("cat-tone-slate");
  const [editIcon, setEditIcon] = useState<CategoryIconKey>("default");

  // Inline delete & reset confirmation state
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  // Per-card quick sub-category input draft map
  const [subDrafts, setSubDrafts] = useState<Record<string, string>>({});

  const stats = useMemo(() => {
    let expenseMains = 0;
    let expenseSubs = 0;
    let incomeMains = 0;
    let incomeSubs = 0;

    for (const main of categories) {
      if (main.group === "income") {
        incomeMains += 1;
        incomeSubs += main.subcategories.length;
      } else {
        expenseMains += 1;
        expenseSubs += main.subcategories.length;
      }
    }

    return {
      totalMains: categories.length,
      totalSubs: expenseSubs + incomeSubs,
      expenseMains,
      expenseSubs,
      incomeMains,
      incomeSubs,
    };
  }, [categories]);

  const filteredCategories = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    return categories.filter((main) => {
      if (groupFilter !== "all" && main.group !== groupFilter) return false;
      if (!needle) return true;
      if (
        main.label.toLowerCase().includes(needle) ||
        main.id.toLowerCase().includes(needle)
      ) {
        return true;
      }
      return main.subcategories.some(
        (sub) =>
          sub.label.toLowerCase().includes(needle) ||
          sub.id.toLowerCase().includes(needle),
      );
    });
  }, [categories, groupFilter, searchQuery]);

  async function persistCategories(
    next: CategoryMainItem[],
    successText = "Saved category settings.",
    toastOpts?: ToastOptions,
  ) {
    setSaving(true);
    setNotice(null);
    try {
      await onSaveTaxonomy(next);
      setNotice({ kind: "success", text: successText });
      toast(
        toastOpts ?? {
          tone: "success",
          title: "Categories saved",
          description: successText,
        },
      );
      return true;
    } catch (error) {
      const errText = errorMessage(error);
      setNotice({ kind: "error", text: errText });
      toast({ tone: "warning", title: "Could not save categories", description: errText });
      return false;
    } finally {
      setSaving(false);
    }
  }

  function closeCreateForm() {
    setShowCreateForm(false);
    setNewName("");
    setNewInitialSubs("");
    setNewGroup("expense");
    setNewTone("cat-tone-emerald");
    setNewIcon("shopping");
  }

  function handleWorkspaceKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.defaultPrevented || event.key !== "Escape" || saving) return;
    if (editingMainId) {
      event.preventDefault();
      closeEditMain();
    } else if (showCreateForm) {
      event.preventDefault();
      closeCreateForm();
    } else if (confirmDeleteId) {
      event.preventDefault();
      setConfirmDeleteId(null);
    } else if (confirmReset) {
      event.preventDefault();
      setConfirmReset(false);
    }
  }

  function openEditMain(main: CategoryMainItem) {
    setConfirmDeleteId(null);
    setEditingMainId(main.id);
    setEditLabel(main.label);
    setEditTone(main.tone);
    setEditIcon(main.icon);
    setNotice(null);
  }

  function closeEditMain() {
    setEditingMainId(null);
    setEditLabel("");
  }

  async function handleSaveEditMain(event: FormEvent<HTMLFormElement>, mainId: string) {
    event.preventDefault();
    if (locked) return;

    const cleanLabel = editLabel.trim();
    if (!cleanLabel) {
      setNotice({ kind: "error", text: "Enter a name for this main category." });
      return;
    }

    const duplicate = categories.some(
      (item) =>
        item.id !== mainId && item.label.trim().toLowerCase() === cleanLabel.toLowerCase(),
    );
    if (duplicate) {
      setNotice({
        kind: "error",
        text: `Another main category is already named “${cleanLabel}”.`,
      });
      return;
    }

    const next = categories.map((item) =>
      item.id === mainId
        ? { ...item, label: cleanLabel, tone: editTone, icon: editIcon }
        : item,
    );

    const ok = await persistCategories(next, "Saved category settings.", {
      tone: "success",
      title: "Category updated",
      description: `Saved changes to “${cleanLabel}”.`,
    });
    if (ok) {
      closeEditMain();
    }
  }

  async function handleCreateMain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (locked) return;

    const cleanName = newName.trim();
    const baseSlug = slugifyCategoryId(cleanName);
    if (!cleanName || !baseSlug) {
      setNotice({ kind: "error", text: "Enter a clear name for the new main category." });
      return;
    }

    const duplicateLabel = categories.some(
      (item) =>
        item.label.trim().toLowerCase() === cleanName.toLowerCase() ||
        item.id.toLowerCase() === baseSlug,
    );
    if (duplicateLabel) {
      setNotice({
        kind: "error",
        text: `A main category named “${cleanName}” already exists.`,
      });
      return;
    }

    const usedIds = collectAllIds(categories);
    const mainId = makeUniqueSlug(baseSlug, usedIds);

    const initialSubs: CategorySubItem[] = [];
    const seenSubLabels = new Set<string>();
    for (const rawPart of newInitialSubs.split(",")) {
      const subLabel = rawPart.trim();
      const subSlug = slugifyCategoryId(subLabel);
      if (!subLabel || !subSlug || seenSubLabels.has(subLabel.toLowerCase())) continue;
      seenSubLabels.add(subLabel.toLowerCase());
      const subId = makeUniqueSlug(subSlug, usedIds, mainId);
      initialSubs.push({ id: subId, label: subLabel });
    }

    const created: CategoryMainItem = {
      id: mainId,
      label: cleanName,
      group: newGroup,
      tone: newTone,
      icon: newIcon,
      subcategories: initialSubs,
    };

    const next = [...categories, created];
    const ok = await persistCategories(next, "Saved category settings.", {
      tone: "success",
      title: "Category created",
      description:
        initialSubs.length > 0
          ? `Added “${cleanName}” with ${initialSubs.length} ${initialSubs.length === 1 ? "sub-category" : "sub-categories"}.`
          : `Added “${cleanName}” to your taxonomy.`,
    });
    if (ok) {
      closeCreateForm();
    }
  }

  async function handleDeleteMain(main: CategoryMainItem) {
    if (locked) return;
    const sameGroupCount = main.group === "income" ? stats.incomeMains : stats.expenseMains;
    if (sameGroupCount <= 1) {
      setNotice({
        kind: "error",
        text: `Keep at least one ${main.group} category in your ledger.`,
      });
      return;
    }

    const next = categories.filter((item) => item.id !== main.id);
    const ok = await persistCategories(next, "Saved category settings.", {
      tone: "danger",
      title: "Category removed",
      description: `Deleted “${main.label}” from your taxonomy.`,
    });
    if (ok) {
      setConfirmDeleteId(null);
      if (editingMainId === main.id) {
        closeEditMain();
      }
    }
  }

  async function handleAddSubcategory(
    event: FormEvent<HTMLFormElement>,
    main: CategoryMainItem,
  ) {
    event.preventDefault();
    if (locked) return;

    const rawLabel = (subDrafts[main.id] ?? "").trim();
    const baseSlug = slugifyCategoryId(rawLabel);
    if (!rawLabel || !baseSlug) {
      setNotice({ kind: "error", text: `Enter a sub-category name for ${main.label}.` });
      return;
    }

    const alreadyInMain = main.subcategories.some(
      (sub) =>
        sub.label.trim().toLowerCase() === rawLabel.toLowerCase() ||
        sub.id.toLowerCase() === baseSlug,
    );
    if (alreadyInMain) {
      setNotice({
        kind: "error",
        text: `“${rawLabel}” is already listed under ${main.label}.`,
      });
      return;
    }

    const usedIds = collectAllIds(categories);
    const subId = makeUniqueSlug(baseSlug, usedIds, main.id);
    const next = categories.map((item) =>
      item.id === main.id
        ? {
            ...item,
            subcategories: [...item.subcategories, { id: subId, label: rawLabel }],
          }
        : item,
    );

    const ok = await persistCategories(next, "Saved category settings.", {
      tone: "success",
      title: "Sub-category added",
      description: `Added “${rawLabel}” under ${main.label}.`,
    });
    if (ok) {
      setSubDrafts((prev) => ({ ...prev, [main.id]: "" }));
    }
  }

  async function handleRemoveSubcategory(mainId: string, subId: string) {
    if (locked) return;
    const parent = categories.find((item) => item.id === mainId);
    const removed = parent?.subcategories.find((sub) => sub.id === subId);
    const next = categories.map((item) =>
      item.id === mainId
        ? {
            ...item,
            subcategories: item.subcategories.filter((sub) => sub.id !== subId),
          }
        : item,
    );
    await persistCategories(next, "Saved category settings.", {
      tone: "danger",
      title: "Sub-category removed",
      description:
        removed && parent
          ? `Removed “${removed.label}” from ${parent.label}.`
          : "Removed sub-category.",
    });
  }

  async function handleConfirmReset() {
    if (locked) return;
    setSaving(true);
    setNotice(null);
    try {
      await onResetTaxonomy();
      setConfirmReset(false);
      setEditingMainId(null);
      setConfirmDeleteId(null);
      setNotice({ kind: "success", text: "Saved category settings." });
      toast({
        tone: "info",
        title: "Defaults restored",
        description: "Restored the 9 default main categories.",
      });
    } catch (error) {
      const errText = errorMessage(error);
      setNotice({ kind: "error", text: errText });
      toast({ tone: "warning", title: "Could not restore defaults", description: errText });
    } finally {
      setSaving(false);
    }
  }

  const accountLabel =
    authUser && !authUser.is_guest
      ? authUser.email || authUser.name || "Personal account"
      : "Guest Demo";

  return (
    <div className="settings-workspace" onKeyDown={handleWorkspaceKeyDown}>
      <section className="settings-bento-strip" aria-label="Workspace and category summary">
        <div className="settings-stat-card settings-stat-hero">
          <div className="settings-stat-top">
            <span className="settings-stat-label">Configured taxonomy</span>
            <span className={"settings-mode-badge" + (isCustom ? " is-custom" : "")}>
              {isCustom ? "Custom taxonomy" : "Default taxonomy"}
            </span>
          </div>
          <div className="settings-stat-value">
            <span className="settings-stat-num">{stats.totalMains}</span>
            <span className="settings-stat-unit">main categories</span>
          </div>
          <p className="settings-stat-meta">
            {stats.totalSubs} sub-categories active across receipts, budgets, and analytics.
          </p>
        </div>

        <div className="settings-stat-card settings-stat-sage">
          <span className="settings-stat-label">Expense categories</span>
          <div className="settings-stat-value">
            <span className="settings-stat-num">{stats.expenseMains}</span>
            <span className="settings-stat-unit">
              {stats.expenseMains === 1 ? "group" : "groups"}
            </span>
          </div>
          <p className="settings-stat-meta">
            {stats.expenseSubs} {stats.expenseSubs === 1 ? "expense sub-category" : "expense sub-categories"}
          </p>
        </div>

        <div className="settings-stat-card settings-stat-glacier">
          <span className="settings-stat-label">Income categories</span>
          <div className="settings-stat-value">
            <span className="settings-stat-num">{stats.incomeMains}</span>
            <span className="settings-stat-unit">
              {stats.incomeMains === 1 ? "group" : "groups"}
            </span>
          </div>
          <p className="settings-stat-meta">
            {stats.incomeSubs} {stats.incomeSubs === 1 ? "income sub-category" : "income sub-categories"}
          </p>
        </div>

        <div className="settings-stat-card settings-stat-apricot">
          <div className="settings-pref-head">
            <span className="settings-stat-label">Workspace preferences</span>
            <ThemeToggle compact />
          </div>
          <dl className="settings-pref-list">
            <div className="settings-pref-row">
              <dt>Base currency</dt>
              <dd className="settings-pref-mono">{currency || "USD"}</dd>
            </div>
            <div className="settings-pref-row">
              <dt>Account mode</dt>
              <dd className="settings-pref-account" title={accountLabel}>
                {accountLabel}
              </dd>
            </div>
          </dl>
        </div>
      </section>

      <section
        className="card settings-studio-card"
        aria-labelledby="settings-categories-heading"
      >
        <div className="settings-studio-head">
          <div className="settings-studio-title-wrap">
            <h2 id="settings-categories-heading">Categories &amp; sub-categories</h2>
            <p className="settings-studio-sub">
              Organize how receipts, manual entries, and budgets group across your workspace.
            </p>
          </div>

          <div className="settings-studio-actions">
            <button
              type="button"
              className="btn btn-brand settings-new-btn"
              disabled={locked}
              aria-expanded={showCreateForm}
              onClick={() => {
                if (showCreateForm) {
                  closeCreateForm();
                } else {
                  setShowCreateForm(true);
                }
                setConfirmReset(false);
                setNotice(null);
              }}
            >
              <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path
                  d="M8 3.25V12.75M3.25 8H12.75"
                  stroke="currentColor"
                  strokeWidth="1.75"
                  strokeLinecap="round"
                />
              </svg>
              <span>New main category</span>
            </button>

            <button
              type="button"
              className="btn btn-ghost settings-reset-btn"
              disabled={locked || !isCustom}
              title={
                isCustom
                  ? "Restore the default category hierarchy"
                  : "Already using default categories"
              }
              onClick={() => {
                setConfirmReset((prev) => !prev);
                closeCreateForm();
                setNotice(null);
              }}
            >
              Reset defaults
            </button>
          </div>
        </div>

        <div className="settings-studio-toolbar">
          <div className="settings-filter-tabs" role="tablist" aria-label="Filter categories by group">
            {(
              [
                { id: "all", label: "All", count: stats.totalMains },
                { id: "expense", label: "Expenses", count: stats.expenseMains },
                { id: "income", label: "Income", count: stats.incomeMains },
              ] as const
            ).map((tab) => {
              const active = groupFilter === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={"settings-filter-tab" + (active ? " is-active" : "")}
                  onClick={() => setGroupFilter(tab.id)}
                >
                  <span>{tab.label}</span>
                  <span className="settings-filter-count">{tab.count}</span>
                </button>
              );
            })}
          </div>

          <div className="settings-search-wrap">
            <svg
              className="settings-search-icon"
              width="15"
              height="15"
              viewBox="0 0 20 20"
              fill="none"
              aria-hidden="true"
            >
              <circle cx="9.25" cy="9.25" r="5.75" stroke="currentColor" strokeWidth="1.6" />
              <path
                d="M13.6 13.6L17 17"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
            <input
              id={searchId}
              name="settings-category-search"
              type="search"
              className="settings-search-input"
              placeholder="Search categories…"
              aria-label="Search categories"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
            />
          </div>
        </div>

        {confirmReset && isCustom && (
          <div className="settings-confirm-bar" role="region" aria-label="Confirm reset defaults">
            <p className="settings-confirm-text">
              Restore the 9 default main categories? Your existing ledger entries stay intact.
            </p>
            <div className="settings-confirm-actions">
              <button
                type="button"
                className="btn btn-brand"
                disabled={locked}
                onClick={handleConfirmReset}
              >
                {saving ? "Resetting…" : "Confirm reset"}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={locked}
                onClick={() => setConfirmReset(false)}
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {notice && (
          <div
            className={
              "settings-status-banner " +
              (notice.kind === "error" ? "is-error" : "is-success")
            }
            role={notice.kind === "error" ? "alert" : "status"}
            aria-live="polite"
          >
            {notice.kind === "success" && <CheckCircleIcon size={16} />}
            <span>{notice.text}</span>
          </div>
        )}

        {createPresence.mounted && (
          <form
            className="settings-create-panel"
            data-state={createPresence.state}
            style={createPresence.state === "closing" ? { pointerEvents: "none" } : undefined}
            onSubmit={handleCreateMain}
            aria-label="Create a new main category"
          >
            <div className="settings-create-grid">
              <div className="glass-field">
                <label htmlFor={createNameId}>Main category name</label>
                <input
                  id={createNameId}
                  type="text"
                  className="settings-text-input"
                  placeholder="e.g. Subscriptions & Media"
                  value={newName}
                  maxLength={80}
                  required
                  disabled={locked}
                  onChange={(event) => setNewName(event.target.value)}
                />
              </div>

              <div className="glass-field">
                <label htmlFor={createGroupId}>Cash-flow group</label>
                <GlassSelect
                  id={createGroupId}
                  ariaLabel="Cash-flow group"
                  value={newGroup}
                  options={GROUP_OPTIONS}
                  disabled={locked}
                  onChange={(nextValue) => {
                    const group = nextValue === "income" ? "income" : "expense";
                    setNewGroup(group);
                    if (group === "income") {
                      setNewTone("cat-tone-mint");
                      setNewIcon("income");
                    }
                  }}
                />
              </div>
            </div>

            <div className="settings-picker-block">
              <span className="settings-picker-label">Mineral color tone</span>
              <div className="settings-tone-row" role="group" aria-label="Mineral color tone">
                {CATEGORY_TONE_OPTIONS.map((opt) => {
                  const selected = newTone === opt.tone;
                  return (
                    <button
                      key={opt.tone}
                      type="button"
                      className={
                        "settings-tone-swatch " + opt.tone + (selected ? " is-selected" : "")
                      }
                      aria-pressed={selected}
                      disabled={locked}
                      onClick={() => setNewTone(opt.tone)}
                    >
                      <span
                        className="settings-swatch-dot"
                        style={{ backgroundColor: opt.dotColor }}
                        aria-hidden="true"
                      />
                      <span>{opt.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="settings-picker-block">
              <span className="settings-picker-label">Category icon</span>
              <div className="settings-icon-grid" role="group" aria-label="Category icon">
                {CATEGORY_ICON_OPTIONS.map((opt) => {
                  const selected = newIcon === opt.icon;
                  return (
                    <button
                      key={opt.icon}
                      type="button"
                      className={
                        "settings-icon-option" + (selected ? " is-selected " + newTone : "")
                      }
                      aria-label={opt.label}
                      aria-pressed={selected}
                      title={opt.label}
                      disabled={locked}
                      onClick={() => setNewIcon(opt.icon)}
                    >
                      <CategoryIcon icon={opt.icon} size={16} />
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="glass-field">
              <label htmlFor={createSubsId}>Initial sub-categories (optional, comma-separated)</label>
              <input
                id={createSubsId}
                type="text"
                className="settings-text-input"
                placeholder="e.g. Cloud storage, News, Podcasts"
                value={newInitialSubs}
                maxLength={240}
                disabled={locked}
                onChange={(event) => setNewInitialSubs(event.target.value)}
              />
            </div>

            <div className="settings-create-actions">
              <button type="submit" className="btn btn-brand" disabled={locked}>
                {saving ? "Creating…" : "Create category"}
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={locked}
                onClick={closeCreateForm}
              >
                Cancel
              </button>
            </div>
          </form>
        )}

        {filteredCategories.length === 0 ? (
          <div className="settings-empty-state">
            <p>No categories match “{searchQuery.trim()}”.</p>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                setSearchQuery("");
                setGroupFilter("all");
              }}
            >
              Clear filter
            </button>
          </div>
        ) : (
          <div className="settings-cat-grid" role="list" aria-label="Configured main categories">
            {filteredCategories.map((main) => {
              const isEditing = editingMainId === main.id;
              const isConfirmingDelete = confirmDeleteId === main.id;
              const groupCount =
                main.group === "income" ? stats.incomeMains : stats.expenseMains;
              const cannotDelete = groupCount <= 1;
              const subDraft = subDrafts[main.id] ?? "";

              return (
                <div
                  key={main.id}
                  className={"settings-cat-card" + (isEditing ? " is-editing" : "")}
                  role="listitem"
                >
                  {isEditing ? (
                    <form
                      className="settings-edit-form"
                      onSubmit={(event) => handleSaveEditMain(event, main.id)}
                      aria-label={`Edit ${main.label}`}
                    >
                      <div className="settings-edit-head">
                        <span
                          className={"cat-avatar settings-cat-avatar " + editTone}
                          aria-hidden="true"
                        >
                          <CategoryIcon icon={editIcon} size={18} />
                        </span>
                        <input
                          id={`settings-edit-name-${main.id}`}
                          name={`category-name-${main.id}`}
                          type="text"
                          className="settings-text-input"
                          aria-label="Category name"
                          value={editLabel}
                          maxLength={80}
                          required
                          disabled={locked}
                          onChange={(event) => setEditLabel(event.target.value)}
                        />
                      </div>

                      <div className="settings-tone-row is-compact" role="group" aria-label="Color tone">
                        {CATEGORY_TONE_OPTIONS.map((opt) => {
                          const selected = editTone === opt.tone;
                          return (
                            <button
                              key={opt.tone}
                              type="button"
                              className={
                                "settings-tone-dot-btn" + (selected ? " is-selected" : "")
                              }
                              aria-label={opt.label}
                              aria-pressed={selected}
                              title={opt.label}
                              disabled={locked}
                              onClick={() => setEditTone(opt.tone)}
                            >
                              <span
                                className="settings-swatch-dot"
                                style={{ backgroundColor: opt.dotColor }}
                                aria-hidden="true"
                              />
                            </button>
                          );
                        })}
                      </div>

                      <div className="settings-icon-grid is-compact" role="group" aria-label="Icon">
                        {CATEGORY_ICON_OPTIONS.map((opt) => {
                          const selected = editIcon === opt.icon;
                          return (
                            <button
                              key={opt.icon}
                              type="button"
                              className={
                                "settings-icon-option" +
                                (selected ? " is-selected " + editTone : "")
                              }
                              aria-label={opt.label}
                              aria-pressed={selected}
                              title={opt.label}
                              disabled={locked}
                              onClick={() => setEditIcon(opt.icon)}
                            >
                              <CategoryIcon icon={opt.icon} size={15} />
                            </button>
                          );
                        })}
                      </div>

                      <div className="settings-edit-actions">
                        <button type="submit" className="btn btn-brand" disabled={locked}>
                          {saving ? "Saving…" : "Save changes"}
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          disabled={locked}
                          onClick={closeEditMain}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  ) : (
                    <div className="settings-cat-head">
                      <div className="settings-cat-ident">
                        <span
                          className={"cat-avatar settings-cat-avatar " + main.tone}
                          aria-hidden="true"
                        >
                          <CategoryIcon icon={main.icon} size={18} />
                        </span>
                        <div className="settings-cat-meta">
                          <h3 className="settings-cat-title">{main.label}</h3>
                          <div className="settings-cat-badges">
                            <span
                              className={
                                "settings-group-badge " +
                                (main.group === "income" ? "is-income" : "is-expense")
                              }
                            >
                              {main.group === "income" ? "Income" : "Expense"}
                            </span>
                            <span className="settings-sub-count">
                              {main.subcategories.length}{" "}
                              {main.subcategories.length === 1 ? "sub-category" : "sub-categories"}
                            </span>
                          </div>
                        </div>
                      </div>

                      <div className="settings-cat-controls">
                        <button
                          type="button"
                          className="settings-icon-btn"
                          aria-label={`Edit ${main.label}`}
                          title={`Edit ${main.label}`}
                          disabled={locked}
                          onClick={() => openEditMain(main)}
                        >
                          <EditPencilIcon size={15} />
                        </button>

                        {isConfirmingDelete ? (
                          <div className="settings-inline-delete">
                            <button
                              type="button"
                              className="settings-danger-confirm-btn"
                              disabled={locked}
                              onClick={() => handleDeleteMain(main)}
                            >
                              Remove
                            </button>
                            <button
                              type="button"
                              className="settings-cancel-mini-btn"
                              disabled={locked}
                              onClick={() => setConfirmDeleteId(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className="settings-icon-btn is-danger"
                            aria-label={`Delete ${main.label}`}
                            title={
                              cannotDelete
                                ? `Keep at least one ${main.group} category`
                                : `Delete ${main.label}`
                            }
                            disabled={locked || cannotDelete}
                            onClick={() => setConfirmDeleteId(main.id)}
                          >
                            <svg
                              width="15"
                              height="15"
                              viewBox="0 0 20 20"
                              fill="none"
                              aria-hidden="true"
                            >
                              <path
                                d="M4.25 6h11.5M8 6V4.5A1.25 1.25 0 0 1 9.25 3.25h1.5A1.25 1.25 0 0 1 12 4.5V6M5.75 6l.7 9.5A1.5 1.5 0 0 0 7.95 16.9h4.1a1.5 1.5 0 0 0 1.5-1.4L14.25 6"
                                stroke="currentColor"
                                strokeWidth="1.6"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                              />
                            </svg>
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  <div className="settings-sub-section">
                    {main.subcategories.length > 0 ? (
                      <div
                        className="settings-sub-list"
                        role="list"
                        aria-label={`${main.label} sub-categories`}
                      >
                        {main.subcategories.map((sub) => (
                          <span
                            key={sub.id}
                            className={"settings-sub-chip " + main.tone}
                            role="listitem"
                          >
                            <span
                              className="settings-sub-dot"
                              style={{ backgroundColor: TONE_DOT_COLOR[main.tone] }}
                              aria-hidden="true"
                            />
                            <span className="settings-sub-label">{sub.label}</span>
                            <button
                              type="button"
                              className="settings-sub-remove"
                              aria-label={`Remove ${sub.label} from ${main.label}`}
                              disabled={locked}
                              onClick={() => handleRemoveSubcategory(main.id, sub.id)}
                            >
                              <svg
                                width="11"
                                height="11"
                                viewBox="0 0 16 16"
                                fill="none"
                                aria-hidden="true"
                              >
                                <path
                                  d="M4.25 4.25L11.75 11.75M11.75 4.25L4.25 11.75"
                                  stroke="currentColor"
                                  strokeWidth="1.8"
                                  strokeLinecap="round"
                                />
                              </svg>
                            </button>
                          </span>
                        ))}
                      </div>
                    ) : (
                      <p className="settings-sub-empty">
                        No sub-categories yet — entries can use {main.label} directly.
                      </p>
                    )}

                    <form
                      className="settings-sub-add-form"
                      onSubmit={(event) => handleAddSubcategory(event, main)}
                    >
                      <input
                        id={`settings-add-sub-${main.id}`}
                        name={`add-sub-${main.id}`}
                        type="text"
                        className="settings-sub-input"
                        placeholder="Add sub-category…"
                        aria-label={`Add sub-category to ${main.label}`}
                        value={subDraft}
                        maxLength={80}
                        disabled={locked}
                        onChange={(event) =>
                          setSubDrafts((prev) => ({
                            ...prev,
                            [main.id]: event.target.value,
                          }))
                        }
                      />
                      <button
                        type="submit"
                        className="settings-sub-add-btn"
                        disabled={locked || !subDraft.trim()}
                      >
                        Add
                      </button>
                    </form>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
