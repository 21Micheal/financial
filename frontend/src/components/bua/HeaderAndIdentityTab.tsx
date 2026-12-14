import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  History,
  Lock,
  MapPin,
  Pencil,
  Plus,
  RotateCcw,
  Save,
  X,
} from "lucide-react";
import { clsx } from "../ui/clsx";
import CustomListbox from "../ui/CustomListbox";
import { AddressMasterModal } from "./AddressMasterModal";
import {
  buaAPI,
  type BUAAddressDesignation,
  type BUAAddressRecord,
  type BUABusinessUnitDetail,
  type BUAGroupNode,
  type BUANameAndAddressesResponse,
  type BUASetupStatus,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  bu: BUABusinessUnitDetail;
  groups: BUAGroupNode[];
  canAdmin: boolean;
  onNotify: (msg: string, tone?: "success" | "error") => void;
  onSaved: () => Promise<void>;
  onViewAudit?: () => void;
}

const DESIGNATION_ORDER: Array<{
  key: BUAAddressDesignation;
  label: string;
  hint: string;
}> = [
  {
    key: "PRIMARY",
    label: "Primary Business Unit Address",
    hint: "SunSystems convention: use Address Code 0000000000.",
  },
  {
    key: "DEFAULT_INVOICE",
    label: "Default Invoice Address",
    hint: "Synced with BUN Invoice Address Code; may differ from primary address.",
  },
  {
    key: "REGISTERED",
    label: "Registered Address",
    hint: "Official statutory / legal registration premises.",
  },
  {
    key: "PHYSICAL",
    label: "Physical Address",
    hint: "Operating site or warehouse street address.",
  },
  {
    key: "POSTAL",
    label: "Postal Address",
    hint: "Mailing or P.O. Box address.",
  },
];

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function isValidUrl(raw: string): boolean {
  if (!raw.trim()) return true;
  try {
    const parsed = new URL(raw.trim());
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function HeaderAndIdentityTab({
  bu,
  groups,
  canAdmin,
  onNotify,
  onSaved,
  onViewAudit,
}: Props) {
  // SunSystems View / Inline Amend mode & sub-tab organization
  const [isAmending, setIsAmending] = useState(false);
  const [subTab, setSubTab] = useState<"identity" | "payment" | "addresses">("identity");

  // Header fields
  const [groupId, setGroupId] = useState(bu.group_id);
  const [name, setName] = useState(bu.name);
  const [description, setDescription] = useState(bu.description || bu.name);
  const [languageDesc, setLanguageDesc] = useState(bu.language_description || "English");
  const [setupStatus, setSetupStatus] = useState<BUASetupStatus>(bu.setup_status);
  const [sscActive, setSscActive] = useState(bu.ssc_active);
  const [comment, setComment] = useState("");

  // BUN & Address fields
  const [identityData, setIdentityData] = useState<BUANameAndAddressesResponse | null>(null);
  const [loadingIdentity, setLoadingIdentity] = useState(true);
  const [lookupCode, setLookupCode] = useState("");
  const [shortHeading, setShortHeading] = useState("");
  const [paymentTermsGroupId, setPaymentTermsGroupId] = useState("");
  const [email, setEmail] = useState("");
  const [webUrl, setWebUrl] = useState("");
  const [preferredPayMethodId, setPreferredPayMethodId] = useState("");
  const [receiptMethodId, setReceiptMethodId] = useState("");
  const [linksMap, setLinksMap] = useState<Record<BUAAddressDesignation, string>>({
    PRIMARY: "",
    DEFAULT_INVOICE: "",
    REGISTERED: "",
    PHYSICAL: "",
    POSTAL: "",
  });

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // Master data modals (always outside <form> tags)
  const [addrModalOpen, setAddrModalOpen] = useState<{ open: boolean; presetCode?: string }>({
    open: false,
  });
  const [newTermsModal, setNewTermsModal] = useState(false);
  const [newTermsForm, setNewTermsForm] = useState({ code: "", name: "", net_days: "30" });
  const [newMethodModal, setNewMethodModal] = useState(false);
  const [newMethodForm, setNewMethodForm] = useState({
    code: "",
    name: "",
    direction: "BOTH" as "PAYMENT" | "RECEIPT" | "BOTH",
  });

  const hydrateHeader = useCallback((b: BUABusinessUnitDetail) => {
    setGroupId(b.group_id);
    setName(b.name);
    setDescription(b.description || b.name);
    setLanguageDesc(b.language_description || "English");
    setSetupStatus(b.setup_status);
    setSscActive(b.ssc_active);
  }, []);

  const hydrateIdentity = useCallback((resp: BUANameAndAddressesResponse) => {
    setIdentityData(resp);
    setDescription(resp.description || resp.name || "");
    setName(resp.name || "");
    setLookupCode(resp.lookup_code || "");
    setShortHeading(resp.short_heading || "");
    setPaymentTermsGroupId(resp.payment_terms_group_id || "");
    setEmail(resp.email || "");
    setWebUrl(resp.web_url || "");
    setPreferredPayMethodId(resp.preferred_payment_method_id || "");
    setReceiptMethodId(resp.payment_receipt_method_id || "");

    const map: Record<BUAAddressDesignation, string> = {
      PRIMARY: "",
      DEFAULT_INVOICE: resp.invoice_address_id || "",
      REGISTERED: "",
      PHYSICAL: "",
      POSTAL: "",
    };
    for (const lnk of resp.address_links) {
      map[lnk.designation] = lnk.address_id;
    }
    if (resp.invoice_address_id) {
      map.DEFAULT_INVOICE = resp.invoice_address_id;
    }
    setLinksMap(map);
  }, []);

  const fetchIdentity = useCallback(async () => {
    setLoadingIdentity(true);
    try {
      const { data: resp } = await buaAPI.getBuNameAndAddresses(bu.id);
      hydrateIdentity(resp);
    } catch (err: any) {
      setError(extractApiError(err, "Failed to load BUN and Address setup."));
    } finally {
      setLoadingIdentity(false);
    }
  }, [bu.id, hydrateIdentity]);

  useEffect(() => {
    hydrateHeader(bu);
  }, [bu, hydrateHeader]);

  useEffect(() => {
    void fetchIdentity();
  }, [fetchIdentity]);

  const fieldErrors = useMemo(() => {
    const errs: Record<string, string> = {};
    if (!name.trim()) errs.name = "Business Unit Name is required.";
    if (!description.trim()) errs.description = "Operating Entity Description is required.";
    if (email.trim() && !EMAIL_RE.test(email.trim())) errs.email = "Enter a valid e-mail address.";
    if (webUrl.trim() && !isValidUrl(webUrl)) {
      errs.web_url = "Enter a valid URL starting with http:// or https://.";
    }
    return errs;
  }, [name, description, email, webUrl]);

  const handleCancelAmend = () => {
    hydrateHeader(bu);
    if (identityData) hydrateIdentity(identityData);
    setComment("");
    setError("");
    setIsAmending(false);
  };

  const handleSaveAmend = async () => {
    setError("");
    if (Object.keys(fieldErrors).length > 0) {
      setError("Correct the highlighted validation errors before saving.");
      return;
    }
    setSaving(true);
    try {
      // 1. Update Header fields (group, language, ssc_active, setup_status)
      await buaAPI.saveSetup(bu.id, {
        header: {
          name: name.trim(),
          description: description.trim(),
          group_id: groupId,
          language_description: languageDesc.trim() || "English",
          ssc_active: sscActive,
          ...(bu.setup_status !== "READY" ? { setup_status: setupStatus } : {}),
        },
        comment: comment.trim() || `Amended Header & BUN for ${bu.code}`,
      });

      // 2. Update BUN & Address Designations
      const { data: updatedIdentity } = await buaAPI.updateBuNameAndAddresses(bu.id, {
        bun: {
          name: name.trim(),
          description: description.trim(),
          lookup_code: lookupCode.trim().toUpperCase(),
          short_heading: shortHeading.trim(),
          payment_terms_group_id: paymentTermsGroupId || null,
          email: email.trim(),
          invoice_address_id: linksMap.DEFAULT_INVOICE || null,
          web_url: webUrl.trim(),
          preferred_payment_method_id: preferredPayMethodId || null,
          payment_receipt_method_id: receiptMethodId || null,
        },
        address_links: DESIGNATION_ORDER.map((d) => ({
          designation: d.key,
          address_id: linksMap[d.key] || null,
        })),
        comment: comment.trim() || `Amended Header & BUN for ${bu.code}`,
      });

      hydrateIdentity(updatedIdentity);
      setComment("");
      setIsAmending(false);
      await onSaved();
      onNotify(`Saved Header, BUN, and Address configuration for ${bu.code}.`, "success");
    } catch (err: any) {
      setError(extractApiError(err, "Failed to save Header, BUN, and Address setup."));
    } finally {
      setSaving(false);
    }
  };

  const handleAddressSaved = (addr: BUAAddressRecord, isNew: boolean) => {
    setIdentityData((prev) => {
      if (!prev) return prev;
      const existing = prev.reference_options.addresses;
      const next = isNew
        ? [...existing, addr].sort((a, b) => a.address_code.localeCompare(b.address_code))
        : existing.map((x) => (x.id === addr.id ? addr : x));
      return {
        ...prev,
        reference_options: { ...prev.reference_options, addresses: next },
      };
    });
    if (isAmending && addr.address_code === "0000000000" && !linksMap.PRIMARY) {
      setLinksMap((prev) => ({ ...prev, PRIMARY: addr.id }));
    }
    onNotify(
      `${isNew ? "Created" : "Updated"} master address ${addr.address_code} (${addr.description}).`,
      "success",
    );
  };

  const handleCreateTermsGroup = async () => {
    if (!newTermsForm.code.trim() || !newTermsForm.name.trim()) {
      onNotify("Code and Name are required for Payment Terms Group.", "error");
      return;
    }
    try {
      const { data: created } = await buaAPI.createPaymentTermsGroup({
        organization_id: bu.organization_id,
        code: newTermsForm.code.trim().toUpperCase(),
        name: newTermsForm.name.trim(),
        net_days: Number(newTermsForm.net_days || "30"),
      });
      setIdentityData((prev) =>
        prev
          ? {
              ...prev,
              reference_options: {
                ...prev.reference_options,
                payment_terms_groups: [...prev.reference_options.payment_terms_groups, created].sort(
                  (a, b) => a.code.localeCompare(b.code),
                ),
              },
            }
          : prev,
      );
      setPaymentTermsGroupId(created.id);
      setNewTermsModal(false);
      setNewTermsForm({ code: "", name: "", net_days: "30" });
      onNotify(`Created Payment Terms Group ${created.code}.`, "success");
    } catch (err: any) {
      onNotify(extractApiError(err, "Failed to create Payment Terms Group."), "error");
    }
  };

  const handleCreatePaymentMethod = async () => {
    if (!newMethodForm.code.trim() || !newMethodForm.name.trim()) {
      onNotify("Code and Name are required for Payment Method.", "error");
      return;
    }
    try {
      const { data: created } = await buaAPI.createPaymentMethod({
        organization_id: bu.organization_id,
        code: newMethodForm.code.trim().toUpperCase(),
        name: newMethodForm.name.trim(),
        direction: newMethodForm.direction,
      });
      setIdentityData((prev) =>
        prev
          ? {
              ...prev,
              reference_options: {
                ...prev.reference_options,
                payment_methods: [...prev.reference_options.payment_methods, created].sort((a, b) =>
                  a.code.localeCompare(b.code),
                ),
              },
            }
          : prev,
      );
      setNewMethodModal(false);
      setNewMethodForm({ code: "", name: "", direction: "BOTH" });
      onNotify(`Created Payment Method ${created.code}.`, "success");
    } catch (err: any) {
      onNotify(extractApiError(err, "Failed to create Payment Method."), "error");
    }
  };

  const addresses = identityData?.reference_options.addresses || [];
  const paymentTermsGroups = identityData?.reference_options.payment_terms_groups || [];
  const paymentMethods = identityData?.reference_options.payment_methods || [];
  const paymentOptions = paymentMethods.filter((m) => m.direction === "PAYMENT" || m.direction === "BOTH");
  const receiptOptions = paymentMethods.filter((m) => m.direction === "RECEIPT" || m.direction === "BOTH");
  const addressOptions = [
    { value: "", label: "— Not Assigned —" },
    ...addresses.map((a) => ({
      value: a.id,
      label: `${a.address_code} — ${a.description}${a.city ? ` (${a.city})` : ""}`,
    })),
  ];
  const hasDefaultPrimaryAddr = addresses.some((a) => a.address_code === "0000000000");

  return (
    <div className="space-y-6 p-6">
      {/* SunSystems View / Inline Amend Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E3E8EF] pb-3.5">
        <div>
          <h3 className="text-sm font-semibold text-[#1F1F1F]">
            Header, Business Unit Name (BUN) &amp; Address Setup
          </h3>
          <p className="text-xs text-[#5F6368]">
            {isAmending
              ? "Amendment Mode active — edit fields directly below, then Save or Cancel."
              : "Viewing Business Unit identity, BUN payment defaults, and Address Setup. Click Amend to edit."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onViewAudit && (
            <button
              type="button"
              onClick={onViewAudit}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            >
              <History className="h-3.5 w-3.5 text-[#287EAD]" />
              Audit History
            </button>
          )}
          {canAdmin && !isAmending && (
            <button
              type="button"
              onClick={() => {
                setError("");
                setIsAmending(true);
              }}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92]"
            >
              <Pencil className="h-3.5 w-3.5" />
              Amend
            </button>
          )}
          {canAdmin && isAmending && (
            <>
              <button
                type="button"
                disabled={saving}
                onClick={handleCancelAmend}
                className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3.5 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Cancel
              </button>
              <button
                type="button"
                disabled={saving || Object.keys(fieldErrors).length > 0}
                onClick={() => void handleSaveAmend()}
                className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {saving ? "Saving..." : "Save Amendments"}
              </button>
            </>
          )}
        </div>
      </div>

      {error && <p className="text-xs font-semibold text-red-700">{error}</p>}

      {/* Sub-tabs organizing Header, Payment/Contact (BUN), and Addresses */}
      <div className="flex flex-wrap border-b border-[#E3E8EF]">
        {[
          {
            id: "identity" as const,
            label: "Identity & General",
            hasError: Boolean(fieldErrors.name || fieldErrors.description),
          },
          {
            id: "payment" as const,
            label: "Payment & Contact (BUN)",
            hasError: Boolean(fieldErrors.email || fieldErrors.web_url),
          },
          {
            id: "addresses" as const,
            label: `Addresses (${DESIGNATION_ORDER.filter((d) => linksMap[d.key]).length}/${DESIGNATION_ORDER.length})`,
            hasError: false,
          },
        ].map((st) => (
          <button
            key={st.id}
            type="button"
            onClick={() => setSubTab(st.id)}
            className={clsx(
              "flex items-center gap-1.5 border-b-2 px-4 py-2 text-xs font-semibold transition-colors",
              subTab === st.id
                ? "border-[#287EAD] text-[#287EAD]"
                : "border-transparent text-[#5F6368] hover:text-[#1F1F1F]",
            )}
          >
            <span>{st.label}</span>
            {st.hasError && <span className="h-1.5 w-1.5 rounded-full bg-red-600" />}
          </button>
        ))}
      </div>

      {/* Sub-tab 1: Core Header Identity */}
      {subTab === "identity" && (
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="block text-xs">
            <span className="mb-1 flex items-center gap-1 font-semibold uppercase tracking-wide text-[#5F6368]">
              Business Unit Code
              <Lock className="h-3 w-3 text-slate-400" />
            </span>
            <input
              disabled
              value={bu.code}
              className="w-full border border-[#C8CDD2] bg-[#F6F8FC] px-3 py-2 font-mono text-sm font-bold text-slate-700"
            />
          </div>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Business Unit Group
            </span>
            <CustomListbox
              ariaLabel="Business Unit Group"
              className="w-full"
              disabled={!isAmending || !canAdmin || bu.has_posted_transactions}
              value={groupId}
              onChange={(val) => setGroupId(val)}
              options={groups.map((g) => ({
                value: g.id,
                label: `${g.name} (${g.group_type_display})`,
              }))}
            />
          </div>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Lookup Code
            </span>
            <input
              disabled={!isAmending}
              maxLength={30}
              value={lookupCode}
              onChange={(e) => setLookupCode(e.target.value.toUpperCase())}
              placeholder="Unique search code"
              className={clsx(
                "w-full border border-[#C8CDD2] px-3 py-2 font-mono text-sm uppercase outline-none focus:border-[#287EAD]",
                !isAmending ? "bg-[#F6F8FC] text-[#444746]" : "bg-white",
              )}
            />
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Short Heading
            </span>
            <input
              disabled={!isAmending}
              maxLength={30}
              value={shortHeading}
              onChange={(e) => setShortHeading(e.target.value)}
              placeholder={description.trim().slice(0, 30) || "Auto-default from description"}
              className={clsx(
                "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                !isAmending ? "bg-[#F6F8FC] text-[#444746]" : "bg-white",
              )}
            />
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Business Unit Name *
            </span>
            <input
              disabled={!isAmending}
              maxLength={150}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={clsx(
                "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                !isAmending ? "bg-[#F6F8FC] text-[#1F1F1F]" : "bg-white",
              )}
            />
            {fieldErrors.name && <span className="mt-1 block text-[11px] text-red-700">{fieldErrors.name}</span>}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Operating Entity Description (BUN) *
            </span>
            <input
              disabled={!isAmending}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className={clsx(
                "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                !isAmending ? "bg-[#F6F8FC] text-[#1F1F1F]" : "bg-white",
              )}
            />
            {fieldErrors.description && (
              <span className="mt-1 block text-[11px] text-red-700">{fieldErrors.description}</span>
            )}
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Language Description
            </span>
            <input
              disabled={!isAmending}
              value={languageDesc}
              onChange={(e) => setLanguageDesc(e.target.value)}
              className={clsx(
                "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                !isAmending ? "bg-[#F6F8FC] text-[#444746]" : "bg-white",
              )}
            />
          </label>

          <div className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Setup Readiness Stage
            </span>
            <CustomListbox
              ariaLabel="Setup Readiness Stage"
              className="w-full"
              disabled={!isAmending || bu.setup_status === "READY"}
              value={setupStatus}
              onChange={(val) => setSetupStatus(val as BUASetupStatus)}
              options={[
                { value: "DRAFT", label: "Draft" },
                { value: "INCOMPLETE", label: "Incomplete (Setup In Progress)" },
                ...(bu.setup_status === "READY" ? [{ value: "READY", label: "Ready" }] : []),
              ]}
            />
          </div>

          <div className="flex items-end pb-2">
            <label className="flex items-center gap-2 text-xs text-[#182332]">
              <input
                type="checkbox"
                disabled={!isAmending}
                checked={sscActive}
                onChange={(e) => setSscActive(e.target.checked)}
              />
              <span>SSC Active ({bu.ssc_connectivity_display})</span>
            </label>
          </div>
        </div>
      </div>
      )}

      {/* Sub-tab 2: BUN Contact & Payment Defaults */}
      {subTab === "payment" && (
      <div className="space-y-4 border border-[#E3E8EF] bg-[#FAFBFD] p-4">
        <div className="flex items-center gap-2 border-b border-[#E3E8EF] pb-2">
          <BookOpen className="h-4 w-4 text-[#287EAD]" />
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[#1F1F1F]">
            Business Unit Name — Payment &amp; Contact Preferences
          </h4>
        </div>

        {loadingIdentity ? (
          <p className="text-xs text-[#5F6368]">Loading BUN details...</p>
        ) : (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="block text-xs">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                  E-mail Address
                </span>
                <input
                  type="email"
                  disabled={!isAmending}
                  maxLength={254}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="finance@company.example"
                  className={clsx(
                    "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                    !isAmending ? "bg-[#F6F8FC] text-[#444746]" : "bg-white",
                  )}
                />
                {fieldErrors.email && (
                  <span className="mt-1 block text-[11px] text-red-700">{fieldErrors.email}</span>
                )}
              </label>

              <label className="block text-xs">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                  Web Page Address
                </span>
                <input
                  disabled={!isAmending}
                  maxLength={255}
                  value={webUrl}
                  onChange={(e) => setWebUrl(e.target.value)}
                  placeholder="https://example.com"
                  className={clsx(
                    "w-full border border-[#C8CDD2] px-3 py-2 text-sm outline-none focus:border-[#287EAD]",
                    !isAmending ? "bg-[#F6F8FC] text-[#444746]" : "bg-white",
                  )}
                />
                {fieldErrors.web_url && (
                  <span className="mt-1 block text-[11px] text-red-700">{fieldErrors.web_url}</span>
                )}
              </label>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <div className="text-xs">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-semibold uppercase tracking-wide text-[#5F6368]">
                    Payment Terms Group Code
                  </span>
                  {canAdmin && isAmending && (
                    <button
                      type="button"
                      onClick={() => setNewTermsModal(true)}
                      className="text-[11px] font-semibold text-[#287EAD] hover:underline"
                    >
                      + New Group
                    </button>
                  )}
                </div>
                <CustomListbox
                  ariaLabel="Payment Terms Group Code"
                  className="w-full"
                  disabled={!isAmending}
                  value={paymentTermsGroupId}
                  onChange={(val) => setPaymentTermsGroupId(val)}
                  options={[
                    { value: "", label: "— Not Specified —" },
                    ...paymentTermsGroups.map((ptg) => ({
                      value: ptg.id,
                      label: `${ptg.code} — ${ptg.name} (${ptg.net_days}d)`,
                    })),
                  ]}
                />
                <span className="mt-1 block text-[11px] text-[#5F6368]">
                  {identityData?.payment_terms_informational_note}
                </span>
              </div>

              <div className="text-xs">
                <div className="mb-1 flex items-center justify-between">
                  <span className="font-semibold uppercase tracking-wide text-[#5F6368]">
                    Preferred Payment Method
                  </span>
                  {canAdmin && isAmending && (
                    <button
                      type="button"
                      onClick={() => setNewMethodModal(true)}
                      className="text-[11px] font-semibold text-[#287EAD] hover:underline"
                    >
                      + New Method
                    </button>
                  )}
                </div>
                <CustomListbox
                  ariaLabel="Preferred Payment Method"
                  className="w-full"
                  disabled={!isAmending}
                  value={preferredPayMethodId}
                  onChange={(val) => setPreferredPayMethodId(val)}
                  options={[
                    { value: "", label: "— Not Specified —" },
                    ...paymentOptions.map((pm) => ({
                      value: pm.id,
                      label: `${pm.code} — ${pm.name}`,
                    })),
                  ]}
                />
              </div>

              <div className="text-xs">
                <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                  Payment Receipt Method
                </span>
                <CustomListbox
                  ariaLabel="Payment Receipt Method"
                  className="w-full"
                  disabled={!isAmending}
                  value={receiptMethodId}
                  onChange={(val) => setReceiptMethodId(val)}
                  options={[
                    { value: "", label: "— Not Specified —" },
                    ...receiptOptions.map((pm) => ({
                      value: pm.id,
                      label: `${pm.code} — ${pm.name}`,
                    })),
                  ]}
                />
              </div>
            </div>
          </>
        )}
      </div>
      )}

      {/* Sub-tab 3: Business Unit Address Setup */}
      {subTab === "addresses" && (
      <div className="space-y-4 border border-[#E3E8EF] bg-[#FAFBFD] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E3E8EF] pb-2">
          <div className="flex items-center gap-2">
            <MapPin className="h-4 w-4 text-[#287EAD]" />
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-[#1F1F1F]">
                Business Unit Address Setup
              </h4>
              <p className="text-[11px] text-[#5F6368]">
                Assign Domain addresses (<code className="font-mono">0000000000</code> primary BU address &amp; separate Default Invoice Address).
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canAdmin && !hasDefaultPrimaryAddr && (
              <button
                type="button"
                onClick={() => setAddrModalOpen({ open: true, presetCode: "0000000000" })}
                className="border border-[#287EAD] bg-white px-3 py-1 text-xs font-semibold text-[#287EAD] hover:bg-[#EEF6FC]"
              >
                <Plus className="mr-1 inline h-3.5 w-3.5" />
                Create 0000000000 Address
              </button>
            )}
            <button
              type="button"
              onClick={() => setAddrModalOpen({ open: true })}
              className="border border-[#C8CDD2] bg-white px-3 py-1 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            >
              Manage Domain Addresses ({addresses.length})
            </button>
          </div>
        </div>

        <div className="grid gap-2.5">
          {DESIGNATION_ORDER.map((item) => {
            const selectedAddr = addresses.find((a) => a.id === linksMap[item.key]);
            return (
              <div
                key={item.key}
                className="grid items-center gap-3 border border-[#E3E8EF] bg-white p-3 md:grid-cols-12"
              >
                <div className="md:col-span-4">
                  <div className="text-xs font-semibold text-[#1F1F1F]">{item.label}</div>
                  <div className="text-[11px] text-[#5F6368]">{item.hint}</div>
                </div>
                <div className="md:col-span-5">
                  <CustomListbox
                    ariaLabel={item.label}
                    className="w-full"
                    disabled={!isAmending}
                    value={linksMap[item.key]}
                    onChange={(val) => setLinksMap((prev) => ({ ...prev, [item.key]: val }))}
                    options={addressOptions}
                  />
                </div>
                <div className="text-[11px] text-[#5F6368] md:col-span-3">
                  {selectedAddr ? (
                    <div>
                      <div className="font-medium text-[#1F1F1F]">{selectedAddr.description}</div>
                      <div>
                        {[selectedAddr.line_1, selectedAddr.city, selectedAddr.country]
                          .filter(Boolean)
                          .join(", ") || "Assigned"}
                      </div>
                    </div>
                  ) : (
                    <span>Not assigned</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
      )}

      {isAmending && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E3E8EF] pt-3">
          <input
            maxLength={255}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Audit comment for Header / BUN amendment..."
            className="min-w-[240px] flex-1 border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#287EAD]"
          />
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={handleCancelAmend}
              className="border border-[#C8CDD2] bg-white px-3.5 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving || Object.keys(fieldErrors).length > 0}
              onClick={() => void handleSaveAmend()}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save Amendments"}
            </button>
          </div>
        </div>
      )}

      {/* Master Modals kept strictly outside any <form> element */}
      {addrModalOpen.open && (
        <AddressMasterModal
          organizationId={bu.organization_id}
          addresses={addresses}
          initialCreateCode={addrModalOpen.presetCode}
          canAdmin={canAdmin}
          onClose={() => setAddrModalOpen({ open: false })}
          onSaved={handleAddressSaved}
        />
      )}

      {newTermsModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-sm border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-4 py-3">
              <h4 className="text-sm font-semibold text-[#1F1F1F]">New Payment Terms Group</h4>
              <button type="button" onClick={() => setNewTermsModal(false)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="space-y-3 p-4 text-xs">
              <label className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Code *</span>
                <input
                  value={newTermsForm.code}
                  onChange={(e) => setNewTermsForm((f) => ({ ...f, code: e.target.value.toUpperCase() }))}
                  placeholder="NET30"
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 font-mono uppercase outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Name *</span>
                <input
                  value={newTermsForm.name}
                  onChange={(e) => setNewTermsForm((f) => ({ ...f, name: e.target.value }))}
                  placeholder="Standard 30 Days"
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Net Days</span>
                <input
                  type="number"
                  min={0}
                  max={3650}
                  value={newTermsForm.net_days}
                  onChange={(e) => setNewTermsForm((f) => ({ ...f, net_days: e.target.value }))}
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 outline-none focus:border-[#287EAD]"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setNewTermsModal(false)}
                  className="border border-[#C8CDD2] px-3 py-1.5 text-xs font-medium text-[#444746]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleCreateTermsGroup()}
                  className="bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {newMethodModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-sm border border-[#C8CDD2] bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-4 py-3">
              <h4 className="text-sm font-semibold text-[#1F1F1F]">New Payment / Receipt Method</h4>
              <button type="button" onClick={() => setNewMethodModal(false)}>
                <X className="h-4 w-4 text-[#5F6368]" />
              </button>
            </div>
            <div className="space-y-3 p-4 text-xs">
              <label className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Code *</span>
                <input
                  value={newMethodForm.code}
                  onChange={(e) => setNewMethodForm((f) => ({ ...f, code: e.target.value.toUpperCase() }))}
                  placeholder="EFT"
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 font-mono uppercase outline-none focus:border-[#287EAD]"
                />
              </label>
              <label className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Name *</span>
                <input
                  value={newMethodForm.name}
                  onChange={(e) => setNewMethodForm((f) => ({ ...f, name: e.target.value }))}
                  placeholder="Electronic Funds Transfer"
                  className="w-full border border-[#C8CDD2] px-3 py-1.5 outline-none focus:border-[#287EAD]"
                />
              </label>
              <div className="block">
                <span className="mb-1 block font-semibold uppercase text-[#5F6368]">Direction</span>
                <CustomListbox
                  ariaLabel="Payment method direction"
                  className="w-full"
                  value={newMethodForm.direction}
                  onChange={(val) =>
                    setNewMethodForm((f) => ({
                      ...f,
                      direction: val as "PAYMENT" | "RECEIPT" | "BOTH",
                    }))
                  }
                  options={[
                    { value: "BOTH", label: "Payment & Receipt" },
                    { value: "PAYMENT", label: "Supplier Payment Only" },
                    { value: "RECEIPT", label: "Customer Receipt Only" },
                  ]}
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setNewMethodModal(false)}
                  className="border border-[#C8CDD2] px-3 py-1.5 text-xs font-medium text-[#444746]"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleCreatePaymentMethod()}
                  className="bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
