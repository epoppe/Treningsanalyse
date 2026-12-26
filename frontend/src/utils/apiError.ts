export interface StructuredApiError {
  code?: string;
  message: string;
  retryable?: boolean;
  request_id?: string;
  last_successful_at?: string | null;
}

const TECHNICAL = /internal server error|traceback|sqlite|select\s|stack/i;

export function norwegianApiMessage(raw: unknown, fallback: string): string {
  if (raw && typeof raw === "object") {
    const payload = raw as Record<string, unknown>;
    const nested = payload.detail && typeof payload.detail === "object"
      ? payload.detail as Record<string, unknown>
      : payload;
    const message = nested.message || nested.detail;
    if (typeof message === "string" && message.trim() && !TECHNICAL.test(message)) {
      return message;
    }
  }
  if (typeof raw === "string" && raw.trim() && !TECHNICAL.test(raw)) {
    try {
      return norwegianApiMessage(JSON.parse(raw), fallback);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

export async function readApiError(response: Response, fallback: string): Promise<Error> {
  const text = await response.text().catch(() => "");
  return new Error(norwegianApiMessage(text, fallback));
}
