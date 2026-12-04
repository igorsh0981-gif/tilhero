import { Component, lazy, Suspense, type ReactNode } from "react";

// sprint 9 (stream T): the QR encoder (qrcode-generator, ≈ 20 kB gzip) is a chunk of its own — only the MFA enrollment
// of the sign-in screen draws a QR code, the start bundle does not carry it
const Qr = lazy(() => import("./Qr").then((m) => ({ default: m.Qr })));

/** The QR code may stay away (no network): the enrollment shows the secret as text right below it. */
class Quiet extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render(): ReactNode {
    return this.state.failed ? null : this.props.children;
  }
}

export function LazyQr({ data, label }: { data: string; label: string }) {
  return (
    <Quiet>
      <Suspense fallback={<span className="spinner" aria-hidden="true" />}>
        <Qr data={data} label={label} />
      </Suspense>
    </Quiet>
  );
}
