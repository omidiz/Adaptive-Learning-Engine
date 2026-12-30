import { errorText } from "./text";

export function LoadError(props: { error: unknown; retry: () => unknown; label?: string }) {
  return (
    <div className="error" role="alert">
      <p>{errorText(props.error)}</p>
      <button onClick={() => void props.retry()}>{props.label ?? "تلاش دوباره"}</button>
    </div>
  );
}
