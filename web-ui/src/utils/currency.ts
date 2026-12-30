export interface UsdCurrencyOptions {
  minimumFractionDigits?: number;
  maximumFractionDigits?: number;
}

const currencyFormatters = new Map<string, Intl.NumberFormat>();

function getCurrencyFormatter(options?: UsdCurrencyOptions): Intl.NumberFormat {
  const min = options?.minimumFractionDigits;
  const max = options?.maximumFractionDigits;
  const key = `${min ?? ''}:${max ?? ''}`;
  let formatter = currencyFormatters.get(key);
  if (!formatter) {
    const formatOptions: Intl.NumberFormatOptions = {
      style: 'currency',
      currency: 'USD',
    };
    if (min !== undefined) formatOptions.minimumFractionDigits = min;
    if (max !== undefined) formatOptions.maximumFractionDigits = max;
    formatter = new Intl.NumberFormat('en-US', formatOptions);
    currencyFormatters.set(key, formatter);
  }
  return formatter;
}

/** Formats a whole-dollar USD amount using en-US separators and leading minus sign. */
export function formatDollars(amount: number | null | undefined): string {
  const value = amount ?? 0;
  const rounded = Math.round(Math.abs(value));
  return `${value < 0 && rounded > 0 ? '-' : ''}$${rounded.toLocaleString('en-US')}`;
}

/** Formats a USD currency amount with cached en-US Intl.NumberFormat instances. */
export function formatUsdCurrency(amount: number, options?: UsdCurrencyOptions): string {
  return getCurrencyFormatter(options).format(amount);
}
