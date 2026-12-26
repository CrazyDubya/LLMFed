import type { ButtonHTMLAttributes } from 'react';
import { cx } from './cx';

export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'danger' | 'link' | 'success' | 'info';
export type ButtonSize = 'xs' | 'sm' | 'md' | 'lg';

// Each variant matches a style the app already uses, so swapping a raw
// <button> for <Button> does not change how it looks.
const VARIANTS: Record<ButtonVariant, string> = {
  primary: 'bg-accent hover:bg-accent-hover disabled:bg-gray-700 disabled:text-gray-400 disabled:shadow-none text-white font-semibold uppercase tracking-wide shadow-poster-sm',
  success: 'bg-success hover:bg-success-hover disabled:bg-gray-700 disabled:text-gray-400 text-white font-medium',
  info: 'bg-info hover:bg-info-hover disabled:bg-gray-700 disabled:text-gray-400 text-white font-medium',
  secondary: 'bg-gray-800 hover:bg-gray-700 disabled:opacity-50 text-gray-200',
  outline: 'border border-gray-700 hover:border-amber-600 disabled:opacity-50 text-gray-200',
  danger: 'border border-red-900 hover:border-red-700 disabled:opacity-50 text-red-300',
  link: 'underline text-amber-400 hover:text-amber-300 disabled:opacity-50',
};

const SIZES: Record<ButtonSize, string> = {
  xs: 'px-3 py-1 text-xs',
  sm: 'px-3 py-1.5 text-sm',
  md: 'px-4 py-2 text-sm',
  lg: 'w-full py-3',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export function Button({ variant = 'primary', size = 'md', className, type = 'button', ...rest }: ButtonProps) {
  return (
    <button
      type={type}
      className={cx(
        'rounded transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400 disabled:cursor-not-allowed',
        VARIANTS[variant],
        variant === 'link' ? undefined : SIZES[size],
        className,
      )}
      {...rest}
    />
  );
}
