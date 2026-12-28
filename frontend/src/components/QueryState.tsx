import type { ReactNode } from "react";

interface Props {
  loading: boolean;
  error: Error | null;
  onRetry?: () => void;
  children: ReactNode;
}

/** Wspólny stan ładowania i błędu. Odświeżanie w tle nie zasłania danych. */
export function QueryState({ loading, error, onRetry, children }: Props) {
  if (loading) {
    return <p className="note">Wczytuję dane</p>;
  }
  if (error) {
    return (
      <div className="notice is-error" role="alert">
        <p>Nie można pobrać danych z serwera: {error.message}</p>
        {onRetry && (
          <button type="button" className="button" onClick={onRetry}>
            Spróbuj ponownie
          </button>
        )}
      </div>
    );
  }
  return <>{children}</>;
}
