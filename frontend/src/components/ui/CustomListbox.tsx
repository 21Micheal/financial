import React, { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export interface ListboxOption {
  value: string;
  label: React.ReactNode;
  disabled?: boolean;
}

interface Props {
  value: string;
  onChange: (value: string) => void;
  options: ListboxOption[];
  placeholder?: string;
  className?: string;
  buttonClassName?: string;
  listClassName?: string;
  optionClassName?: string;
  ariaLabel?: string;
  disabled?: boolean;
}

export default function CustomListbox({
  value,
  onChange,
  options,
  placeholder = "Select...",
  className = "",
  buttonClassName = "",
  listClassName = "",
  optionClassName = "",
  ariaLabel,
  disabled = false,
}: Props) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [popoverStyle, setPopoverStyle] = useState<React.CSSProperties>({
    top: 0,
    left: 0,
    width: 224,
    maxHeight: 224,
  });
  const rootRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const popoverRef = useRef<HTMLUListElement | null>(null);
  const listboxId = useId();

  useEffect(() => {
    function onDocClick(e: MouseEvent) {
      if (!(e.target instanceof Node)) return;

      const clickedButton = rootRef.current?.contains(e.target);
      const clickedPopover = popoverRef.current?.contains(e.target);

      if (!clickedButton && !clickedPopover) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (!open) setActiveIndex(null);
  }, [open]);

  useLayoutEffect(() => {
    if (!open || !buttonRef.current) return;

    const updatePosition = () => {
      if (!buttonRef.current) return;

      const buttonRect = buttonRef.current.getBoundingClientRect();
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;
      const padding = 8;
      const gap = 4;
      const preferredWidth = 320;
      const maxDropdownWidth = Math.min(480, Math.max(160, viewportWidth - padding * 2));
      const width = Math.min(
        maxDropdownWidth,
        Math.max(Math.ceil(buttonRect.width), Math.min(preferredWidth, maxDropdownWidth)),
      );

      let left = buttonRect.left;
      if (left + width + padding > viewportWidth) {
        left = buttonRect.right - width;
      }
      left = Math.max(padding, Math.min(left, viewportWidth - width - padding));

      const spaceBelow = viewportHeight - buttonRect.bottom - gap - padding;
      const spaceAbove = buttonRect.top - gap - padding;
      const shouldOpenAbove = spaceBelow < 180 && spaceAbove > spaceBelow;
      const availableHeight = shouldOpenAbove ? spaceAbove : spaceBelow;
      const maxHeight = Math.max(120, Math.min(320, availableHeight));
      const top = shouldOpenAbove
        ? Math.max(padding, buttonRect.top - gap - maxHeight)
        : Math.min(buttonRect.bottom + gap, viewportHeight - padding - maxHeight);

      setPopoverStyle({
        top,
        left,
        width,
        maxHeight,
      });
    };

    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);

    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open]);

  useEffect(() => {
    if (open) {
      const idx = options.findIndex((o) => o.value === value && !o.disabled);
      setActiveIndex(idx >= 0 ? idx : null);
    }
  }, [open, options, value]);

  const optionRefs = useRef<Array<HTMLLIElement | null>>([]);

  function nextEnabledIndex(start: number, delta: 1 | -1): number | null {
    if (options.length === 0) return null;
    let idx = start;
    for (let step = 0; step < options.length; step++) {
      if (!options[idx]?.disabled) return idx;
      idx = (idx + delta + options.length) % options.length;
    }
    return null;
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (disabled) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActiveIndex((current) => {
        const start = current == null ? 0 : Math.min(options.length - 1, current + 1);
        return nextEnabledIndex(start, 1);
      });
      return;
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      setActiveIndex((current) => {
        const start = current == null ? options.length - 1 : Math.max(0, current - 1);
        return nextEnabledIndex(start, -1);
      });
      return;
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (open && activeIndex != null && !options[activeIndex]?.disabled) {
        onChange(options[activeIndex].value);
        setOpen(false);
        buttonRef.current?.focus();
      } else {
        setOpen(true);
      }
      return;
    } else if (e.key === "Escape") {
      setOpen(false);
      buttonRef.current?.focus();
      return;
    }
  }

  useEffect(() => {
    if (activeIndex != null && optionRefs.current[activeIndex]) {
      optionRefs.current[activeIndex]?.scrollIntoView({ block: "nearest" });
    }
  }, [activeIndex]);

  const selectedOption = options.find((o) => o.value === value);

  return (
    <div ref={rootRef} className={`relative inline-block max-w-full ${className}`}>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => !disabled && setOpen((v) => !v)}
        onKeyDown={onKeyDown}
        className={`flex w-full min-w-0 items-center justify-between gap-2 border border-[#C8CDD2] bg-white px-3 py-2 text-left text-xs text-[#1F1F1F] transition-colors hover:border-[#94A3B8] ${buttonClassName} ${disabled ? "cursor-not-allowed bg-[#F6F8FC] text-[#5F6368] opacity-70" : "cursor-pointer"} focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#287EAD]`}
      >
        <span className="min-w-0 truncate">
          {selectedOption ? selectedOption.label : <span className="text-[#5F6368]">{placeholder}</span>}
        </span>
        <svg
          xmlns="http://www.w3.org/2000/svg"
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          className="shrink-0 text-[#5F6368]"
          aria-hidden="true"
        >
          <path d="M6 9l6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>

      {open &&
        createPortal(
          <ul
            ref={popoverRef}
            id={listboxId}
            role="listbox"
            tabIndex={-1}
            aria-label={ariaLabel}
            className={`fixed z-[70] overflow-x-hidden overflow-y-auto border border-[#C8CDD2] bg-white py-1 shadow-lg ${listClassName}`}
            onKeyDown={onKeyDown}
            style={popoverStyle}
          >
            {options.length === 0 ? (
              <li className="px-3 py-2 text-xs text-[#5F6368]">No options available</li>
            ) : (
              options.map((opt, idx) => {
                const selected = opt.value === value;
                const active = idx === activeIndex;
                return (
                  <li
                    ref={(el) => (optionRefs.current[idx] = el)}
                    key={String(opt.value) + idx}
                    role="option"
                    aria-selected={selected}
                    aria-disabled={opt.disabled}
                    onClick={() => {
                      if (opt.disabled) return;
                      onChange(opt.value);
                      setOpen(false);
                      buttonRef.current?.focus();
                    }}
                    onMouseEnter={() => !opt.disabled && setActiveIndex(idx)}
                    className={`px-3 py-2 text-xs leading-snug transition-colors ${optionClassName} ${
                      opt.disabled
                        ? "cursor-not-allowed text-[#9AA0A6] opacity-60"
                        : selected
                        ? "cursor-pointer bg-[#EEF6FC] font-semibold text-[#287EAD]"
                        : active
                        ? "cursor-pointer bg-[#F6F8FC] text-[#1F1F1F]"
                        : "cursor-pointer text-[#1F1F1F]"
                    }`}
                  >
                    <span className="block break-words">{opt.label}</span>
                  </li>
                );
              })
            )}
          </ul>,
          document.body,
        )}
    </div>
  );
}
