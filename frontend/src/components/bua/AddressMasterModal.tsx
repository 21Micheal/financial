import { useState, type FormEvent } from "react";
import { Building2, Edit3, Plus, Search, X } from "lucide-react";
import { clsx } from "../ui/clsx";
import { buaAPI, type BUAAddressRecord } from "../../services/api";
import { extractApiError } from "../../lib/buaValidation";

interface Props {
  organizationId?: string;
  addresses: BUAAddressRecord[];
  initialCreateCode?: string;
  initialEditAddress?: BUAAddressRecord | null;
  canAdmin: boolean;
  onClose: () => void;
  onSaved: (address: BUAAddressRecord, isNew: boolean) => void;
}

interface AddressFormState {
  address_code: string;
  description: string;
  contact_name: string;
  line_1: string;
  line_2: string;
  line_3: string;
  city: string;
  state_county: string;
  postal_code: string;
  country: string;
  telephone: string;
  alt_telephone: string;
  email: string;
  notes: string;
  is_active: boolean;
}

function emptyForm(code = ""): AddressFormState {
  return {
    address_code: code,
    description: "",
    contact_name: "",
    line_1: "",
    line_2: "",
    line_3: "",
    city: "",
    state_county: "",
    postal_code: "",
    country: "",
    telephone: "",
    alt_telephone: "",
    email: "",
    notes: "",
    is_active: true,
  };
}

function fromAddress(addr: BUAAddressRecord): AddressFormState {
  return {
    address_code: addr.address_code,
    description: addr.description,
    contact_name: addr.contact_name || "",
    line_1: addr.line_1 || "",
    line_2: addr.line_2 || "",
    line_3: addr.line_3 || "",
    city: addr.city || "",
    state_county: addr.state_county || "",
    postal_code: addr.postal_code || "",
    country: addr.country || "",
    telephone: addr.telephone || "",
    alt_telephone: addr.alt_telephone || "",
    email: addr.email || "",
    notes: addr.notes || "",
    is_active: addr.is_active,
  };
}

export function AddressMasterModal({
  organizationId,
  addresses,
  initialCreateCode = "",
  initialEditAddress = null,
  canAdmin,
  onClose,
  onSaved,
}: Props) {
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<BUAAddressRecord | null>(initialEditAddress);
  const [form, setForm] = useState<AddressFormState>(
    initialEditAddress ? fromAddress(initialEditAddress) : emptyForm(initialCreateCode),
  );
  const [mode, setMode] = useState<"list" | "form">(
    initialCreateCode || initialEditAddress ? "form" : "list",
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const filtered = addresses.filter((a) => {
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      a.address_code.toLowerCase().includes(q) ||
      a.description.toLowerCase().includes(q) ||
      (a.city || "").toLowerCase().includes(q) ||
      (a.contact_name || "").toLowerCase().includes(q)
    );
  });

  const openCreate = (presetCode = "") => {
    setEditing(null);
    setForm(emptyForm(presetCode));
    setError("");
    setMode("form");
  };

  const openEdit = (addr: BUAAddressRecord) => {
    setEditing(addr);
    setForm(fromAddress(addr));
    setError("");
    setMode("form");
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    if (!form.address_code.trim()) {
      setError("Address Code is required.");
      return;
    }
    if (!form.description.trim()) {
      setError("Address Description is required.");
      return;
    }
    setSaving(true);
    try {
      if (editing) {
        const { data } = await buaAPI.updateAddress(editing.id, {
          ...form,
          address_code: form.address_code.trim().toUpperCase(),
          description: form.description.trim(),
        });
        onSaved(data, false);
      } else {
        const { data } = await buaAPI.createAddress({
          ...form,
          organization_id: organizationId,
          address_code: form.address_code.trim().toUpperCase(),
          description: form.description.trim(),
        });
        onSaved(data, true);
      }
      setMode("list");
    } catch (err: any) {
      setError(extractApiError(err, "Failed to save address record."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col border border-[#C8CDD2] bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-[#C8CDD2] bg-[#F6F8FC] px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Building2 className="h-4 w-4 text-[#287EAD]" />
            <div>
              <h3 className="text-sm font-semibold text-[#1F1F1F]">
                Domain Addresses Administration
              </h3>
              <p className="text-xs text-[#5F6368]">
                Reusable master addresses shared across business units (use <code className="font-mono">0000000000</code> for primary BU address).
              </p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="text-[#5F6368] hover:text-[#1F1F1F]">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          {mode === "list" ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative w-64">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#5F6368]" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search code, description, city..."
                    className="w-full border border-[#C8CDD2] py-1.5 pl-8 pr-3 text-xs outline-none focus:border-[#287EAD]"
                  />
                </div>
                {canAdmin && (
                  <div className="flex items-center gap-2">
                    {!addresses.some((a) => a.address_code === "0000000000") && (
                      <button
                        type="button"
                        onClick={() => openCreate("0000000000")}
                        className="border border-[#287EAD] bg-white px-3 py-1.5 text-xs font-semibold text-[#287EAD] hover:bg-[#EEF6FC]"
                      >
                        + Create BU Default (0000000000)
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => openCreate("")}
                      className="inline-flex items-center gap-1 bg-[#287EAD] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92]"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      New Address
                    </button>
                  </div>
                )}
              </div>

              <div className="overflow-x-auto border border-[#C8CDD2]">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-[#C8CDD2] bg-[#F6F8FC] text-[11px] font-semibold uppercase text-[#5F6368]">
                    <tr>
                      <th className="px-3 py-2">Code</th>
                      <th className="px-3 py-2">Description</th>
                      <th className="px-3 py-2">Contact &amp; Address</th>
                      <th className="px-3 py-2">Telephone / Email</th>
                      <th className="px-3 py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E3E8EF]">
                    {filtered.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-3 py-8 text-center text-[#5F6368]">
                          No address records defined yet in this Domain.
                        </td>
                      </tr>
                    ) : (
                      filtered.map((addr) => (
                        <tr key={addr.id} className="hover:bg-[#F6F8FC]/60">
                          <td className="px-3 py-2 font-mono font-semibold text-[#287EAD]">
                            {addr.address_code}
                          </td>
                          <td className="px-3 py-2 font-medium text-[#1F1F1F]">
                            {addr.description}
                          </td>
                          <td className="px-3 py-2 text-[#444746]">
                            {[addr.contact_name, addr.line_1, addr.city, addr.country]
                              .filter(Boolean)
                              .join(", ") || "—"}
                          </td>
                          <td className="px-3 py-2 text-[#5F6368]">
                            {[addr.telephone, addr.email].filter(Boolean).join(" • ") || "—"}
                          </td>
                          <td className="px-3 py-2 text-right">
                            {canAdmin && (
                              <button
                                type="button"
                                onClick={() => openEdit(addr)}
                                className="inline-flex items-center gap-1 border border-[#C8CDD2] bg-white px-2.5 py-1 text-[11px] font-medium text-[#444746] hover:bg-[#F6F8FC]"
                              >
                                <Edit3 className="h-3 w-3" />
                                Edit
                              </button>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSave} className="space-y-4 text-xs">
              {error && <p className="font-medium text-red-700">{error}</p>}

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Address Code *
                  </span>
                  <input
                    required
                    maxLength={20}
                    disabled={Boolean(editing)}
                    value={form.address_code}
                    onChange={(e) => setForm((f) => ({ ...f, address_code: e.target.value.toUpperCase() }))}
                    placeholder="e.g. 0000000000 or INV01"
                    className={clsx(
                      "w-full border border-[#C8CDD2] px-3 py-1.5 font-mono text-sm uppercase outline-none focus:border-[#287EAD]",
                      editing && "bg-[#F6F8FC] text-[#5F6368]",
                    )}
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Address Description *
                  </span>
                  <input
                    required
                    maxLength={150}
                    value={form.description}
                    onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                    placeholder="Head Office / Registered Premises"
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Contact Name
                  </span>
                  <input
                    maxLength={150}
                    value={form.contact_name}
                    onChange={(e) => setForm((f) => ({ ...f, contact_name: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    E-mail Address
                  </span>
                  <input
                    type="email"
                    maxLength={254}
                    value={form.email}
                    onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Address Line 1
                  </span>
                  <input
                    maxLength={150}
                    value={form.line_1}
                    onChange={(e) => setForm((f) => ({ ...f, line_1: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Address Line 2
                  </span>
                  <input
                    maxLength={150}
                    value={form.line_2}
                    onChange={(e) => setForm((f) => ({ ...f, line_2: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Address Line 3
                  </span>
                  <input
                    maxLength={150}
                    value={form.line_3}
                    onChange={(e) => setForm((f) => ({ ...f, line_3: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-4">
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    City / Town
                  </span>
                  <input
                    maxLength={100}
                    value={form.city}
                    onChange={(e) => setForm((f) => ({ ...f, city: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    County / State
                  </span>
                  <input
                    maxLength={100}
                    value={form.state_county}
                    onChange={(e) => setForm((f) => ({ ...f, state_county: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Postal Code
                  </span>
                  <input
                    maxLength={30}
                    value={form.postal_code}
                    onChange={(e) => setForm((f) => ({ ...f, postal_code: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Country
                  </span>
                  <input
                    maxLength={100}
                    value={form.country}
                    onChange={(e) => setForm((f) => ({ ...f, country: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Telephone
                  </span>
                  <input
                    maxLength={40}
                    value={form.telephone}
                    onChange={(e) => setForm((f) => ({ ...f, telephone: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block font-semibold uppercase tracking-wide text-[#5F6368]">
                    Alternative Telephone / Fax
                  </span>
                  <input
                    maxLength={40}
                    value={form.alt_telephone}
                    onChange={(e) => setForm((f) => ({ ...f, alt_telephone: e.target.value }))}
                    className="w-full border border-[#C8CDD2] px-3 py-1.5 text-sm outline-none focus:border-[#287EAD]"
                  />
                </label>
              </div>

              <div className="flex justify-end gap-2 border-t border-[#E3E8EF] pt-3">
                <button
                  type="button"
                  onClick={() => setMode("list")}
                  className="border border-[#C8CDD2] bg-white px-4 py-1.5 text-xs font-medium text-[#444746] hover:bg-[#F6F8FC]"
                >
                  Back to Addresses
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="bg-[#287EAD] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#1f6a92] disabled:opacity-50"
                >
                  {saving ? "Saving..." : editing ? "Save Address Changes" : "Create Address"}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
