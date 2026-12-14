import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { BookOpen, History, MapPin, Plus, RotateCcw, Save, X } from "lucide-react";
import CustomListbox from "../ui/CustomListbox";
import { AddressMasterModal } from "./AddressMasterModal";
import {
  buaAPI,
  type BUAAddressDesignation,
  type BUAAddressRecord,
  type BUANameAndAddressesResponse,
} from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  buId: string;
  organizationId: string;
  canAdmin: boolean;
  onNotify: (msg: string, tone?: "success" | "error") => void;
  onSavedHeaderSync?: () => void;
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

export function BusinessUnitIdentitySection({
  buId,
  organizationId,
  canAdmin,
  onNotify,
  onSavedHeaderSync,
  onViewAudit,
}: Props) {
  const [data, setData] = useState<BUANameAndAddressesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [formError, setFormError] = useState("");

  // Form fields
  const [description, setDescription] = useState("");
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

  // Master data modals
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

  const hydrate = useCallback((resp: BUANameAndAddressesResponse) => {
    setData(resp);
    setDescription(resp.description || resp.name || "");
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
    setLoading(true);
    setLoadError("");
    try {
      const { data: resp } = await buaAPI.getBuNameAndAddresses(buId);
      hydrate(resp);
    } catch (err: any) {
      setLoadError(extractApiError(err, "Failed to load Business Unit Name & Addresses."));
    } finally {
      setLoading(false);
    }
  }, [buId, hydrate]);

  useEffect(() => {
    void fetchIdentity();
  }, [fetchIdentity]);

  const fieldErrors = useMemo(() => {
    const errs: Record<string, string> = {};
    if (!description.trim()) errs.description = "Operating entity description is required.";
    if (email.trim() && !EMAIL_RE.test(email.trim())) errs.email = "Enter a valid e-mail address.";
    if (webUrl.trim() && !isValidUrl(webUrl)) {
      errs.web_url = "Enter a valid URL starting with http:// or https://.";
    }
    return errs;
  }, [description, email, webUrl]);

  const isDirty = useMemo(() => {
    if (!data) return false;
    const origMap: Record<BUAAddressDesignation, string> = {
      PRIMARY: "",
      DEFAULT_INVOICE: data.invoice_address_id || "",
      REGISTERED: "",
      PHYSICAL: "",
      POSTAL: "",
    };
    for (const lnk of data.address_links) {
      origMap[lnk.designation] = lnk.address_id;
    }
    return (
      description !== (data.description || data.name || "") ||
      lookupCode !== (data.lookup_code || "") ||
      shortHeading !== (data.short_heading || "") ||
      paymentTermsGroupId !== (data.payment_terms_group_id || "") ||
      email !== (data.email || "") ||
      webUrl !== (data.web_url || "") ||
      preferredPayMethodId !== (data.preferred_payment_method_id || "") ||
      receiptMethodId !== (data.payment_receipt_method_id || "") ||
      DESIGNATION_ORDER.some((d) => linksMap[d.key] !== origMap[d.key])
    );
  }, [
    data,
    description,
    lookupCode,
    shortHeading,
    paymentTermsGroupId,
    email,
    webUrl,
    preferredPayMethodId,
    receiptMethodId,
    linksMap,
  ]);

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setFormError("");
    if (Object.keys(fieldErrors).length > 0) {
      setFormError("Correct the validation errors before saving.");
      return;
    }
    setSaving(true);
    try {
      const { data: updated } = await buaAPI.updateBuNameAndAddresses(buId, {
        bun: {
          description: description.trim(),
          name: description.trim().slice(0, 150),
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
      });
      hydrate(updated);
      onNotify("Saved Business Unit Name and Address Setup.", "success");
      onSavedHeaderSync?.();
    } catch (err: any) {
      setFormError(extractApiError(err, "Failed to save Business Unit Name & Address configuration."));
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = () => {
    if (data) {
      hydrate(data);
      setFormError("");
    }
  };

  const handleAddressSaved = (addr: BUAAddressRecord, isNew: boolean) => {
    setData((prev) => {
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
    if (addr.address_code === "0000000000" && !linksMap.PRIMARY) {
      setLinksMap((prev) => ({ ...prev, PRIMARY: addr.id }));
    }
    onNotify(
      `${isNew ? "Created" : "Updated"} master address ${addr.address_code} (${addr.description}).`,
      "success",
    );
  };

  const handleCreateTermsGroup = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const { data: created } = await buaAPI.createPaymentTermsGroup({
        organization_id: organizationId,
        code: newTermsForm.code.trim().toUpperCase(),
        name: newTermsForm.name.trim(),
        net_days: Number(newTermsForm.net_days || "30"),
      });
      setData((prev) =>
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

  const handleCreatePaymentMethod = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const { data: created } = await buaAPI.createPaymentMethod({
        organization_id: organizationId,
        code: newMethodForm.code.trim().toUpperCase(),
        name: newMethodForm.name.trim(),
        direction: newMethodForm.direction,
      });
      setData((prev) =>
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

  if (loading) {
    return <div className="p-6 text-sm text-[#5F6368]">Loading Business Unit Name &amp; Addresses...</div>;
  }

  if (loadError || !data) {
    return <div className="p-6 text-sm text-red-700">{loadError || "Unable to load BUN setup."}</div>;
  }

  const addresses = data.reference_options.addresses;
  const paymentTermsGroups = data.reference_options.payment_terms_groups;
  const paymentMethods = data.reference_options.payment_methods;

  const paymentOptions = paymentMethods.filter(
    (m) => m.direction === "PAYMENT" || m.direction === "BOTH",
  );
  const receiptOptions = paymentMethods.filter(
    (m) => m.direction === "RECEIPT" || m.direction === "BOTH",
  );
  const addressOptions = [
    { value: "", label: "— Not Assigned —" },
    ...addresses.map((a) => ({
      value: a.id,
      label: `${a.address_code} — ${a.description}${a.city ? ` (${a.city})` : ""}`,
    })),
  ];

  const hasDefaultPrimaryAddr = addresses.some((a) => a.address_code === "0000000000");

  return (
    <form onSubmit={handleSave} className="space-y-6 p-6">
      {formError && <p className="text-xs font-semibold text-red-700">{formError}</p>}

      {/* BUN Identity & Contact Section */}
      <div className="space-y-4 border border-[#E3E8EF] bg-[#FAFBFD] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E3E8EF] pb-2.5">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-[#287EAD]" />
            <div>
              <h3 className="text-sm font-semibold text-[#1F1F1F]">
                Business Unit Name (BUN)
              </h3>
              <p className="text-[11px] text-[#5F6368]">
                Authoritative operating entity identity, search lookup code, and default payment/contact details.
              </p>
            </div>
          </div>
          {onViewAudit && (
            <button
              type="button"
              onClick={onViewAudit}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-3 py-1 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            >
              <History className="h-3.5 w-3.5 text-[#287EAD]" />
              View Audit History
            </button>
          )}
        </div>

        <div className="grid gap-4 md:grid-cols-3">
          <label className="block text-xs md:col-span-2">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Description (Operating Entity Name) *
            </span>
            <input
              required
              disabled={!canAdmin}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Full legal or operating entity name"
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
            {fieldErrors.description && (
              <span className="mt-1 block text-[11px] text-red-700">{fieldErrors.description}</span>
            )}
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Lookup Code
            </span>
            <input
              disabled={!canAdmin}
              maxLength={30}
              value={lookupCode}
              onChange={(e) => setLookupCode(e.target.value.toUpperCase())}
              placeholder="Optional unique search alias"
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 font-mono text-sm uppercase outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
            <span className="mt-1 block text-[11px] text-[#5F6368]">
              Unique within Domain for quick search.
            </span>
          </label>
        </div>

        <div className="grid gap-4 md:grid-cols-3">
          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              Short Heading
            </span>
            <input
              disabled={!canAdmin}
              maxLength={30}
              value={shortHeading}
              onChange={(e) => setShortHeading(e.target.value)}
              placeholder={description.trim().slice(0, 30) || "Auto-generated from Description"}
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
            />
            <span className="mt-1 block text-[11px] text-[#5F6368]">
              Leave blank to default automatically from Description.
            </span>
          </label>

          <label className="block text-xs">
            <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
              E-mail Address
            </span>
            <input
              type="email"
              disabled={!canAdmin}
              maxLength={254}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="finance@company.example"
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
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
              disabled={!canAdmin}
              maxLength={255}
              value={webUrl}
              onChange={(e) => setWebUrl(e.target.value)}
              placeholder="https://example.com"
              className="w-full border border-[#C8CDD2] bg-white px-3 py-2 text-sm outline-none focus:border-[#287EAD] disabled:bg-slate-100"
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
              {canAdmin && (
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
              disabled={!canAdmin}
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
              {data.payment_terms_informational_note}
            </span>
          </div>

          <div className="text-xs">
            <div className="mb-1 flex items-center justify-between">
              <span className="font-semibold uppercase tracking-wide text-[#5F6368]">
                Preferred Payment Method
              </span>
              {canAdmin && (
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
              disabled={!canAdmin}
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
              disabled={!canAdmin}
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
      </div>

      {/* Business Unit Address Setup */}
      <div className="space-y-4 border border-[#E3E8EF] bg-[#FAFBFD] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E3E8EF] pb-2.5">
          <div className="flex items-center gap-2">
            <MapPin className="h-4 w-4 text-[#287EAD]" />
            <div>
              <h3 className="text-sm font-semibold text-[#1F1F1F]">
                Business Unit Address Setup
              </h3>
              <p className="text-[11px] text-[#5F6368]">
                Link existing Domain master addresses to this Business Unit (supports <code className="font-mono">0000000000</code> and separate Default Invoice Address).
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canAdmin && !hasDefaultPrimaryAddr && (
              <button
                type="button"
                onClick={() => setAddrModalOpen({ open: true, presetCode: "0000000000" })}
                className="border border-[#287EAD] bg-white px-3 py-1.5 text-xs font-semibold text-[#287EAD] hover:bg-[#EEF6FC]"
              >
                <Plus className="mr-1 inline h-3.5 w-3.5" />
                Create 0000000000 Address
              </button>
            )}
            <button
              type="button"
              onClick={() => setAddrModalOpen({ open: true })}
              className="border border-[#C8CDD2] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1F1F] hover:bg-[#F6F8FC]"
            >
              Manage Domain Addresses ({addresses.length})
            </button>
          </div>
        </div>

        <div className="grid gap-3">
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
                    disabled={!canAdmin}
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
                          .join(", ") || "No street lines"}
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

      {/* Save / Cancel Bar */}
      {canAdmin && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E3E8EF] pt-4">
          <div className="text-xs text-[#5F6368]">
            {isDirty ? (
              <span className="font-semibold text-amber-700">Unsaved changes in BUN / Addresses.</span>
            ) : (
              <span>Business Unit Name &amp; Address designations are up to date.</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!isDirty || saving}
              onClick={handleCancel}
              className="inline-flex items-center gap-1.5 border border-[#C8CDD2] bg-white px-4 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC] disabled:opacity-40"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Cancel Changes
            </button>
            <button
              type="submit"
              disabled={saving || Object.keys(fieldErrors).length > 0}
              className="inline-flex items-center gap-1.5 bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save BUN & Addresses"}
            </button>
          </div>
        </div>
      )}

      {addrModalOpen.open && (
        <AddressMasterModal
          organizationId={organizationId}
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
                  onClick={(e) => void handleCreateTermsGroup(e)}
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
                  onClick={(e) => void handleCreatePaymentMethod(e)}
                  className="bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </form>
  );
}
