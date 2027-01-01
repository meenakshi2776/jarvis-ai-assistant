/** Shapes returned by the API. Keep in step with backend/app/schemas.py. */

export interface Profile { display_name: string; timezone: string; theme: "dark" | "light" }
export interface Assistant {
  name: string; greeting: string; personality: string; tone: "casual" | "formal";
  response_length: "short" | "detailed"; language: string; voice: string; speech_rate: number;
  speak_replies: boolean; wake_phrase: string; wake_enabled: boolean; memory_enabled: boolean;
}
export interface NotificationPrefs {
  reminders: boolean; tasks: boolean; updates: boolean; briefing: boolean; briefing_time: string;
}
export interface Me {
  id: string; email: string; role: "user" | "admin"; email_verified: boolean; created_at: string;
  profile: Profile; assistant: Assistant; notifications: NotificationPrefs;
}
export type ToolStatus = "running" | "succeeded" | "failed" | "needs_confirmation" | "declined";
export interface ToolExecution {
  id: string; conversation_id: string | null; message_id: string | null; tool: string; label: string;
  arguments: Record<string, unknown>; status: ToolStatus; result: string; created_at: string;
}
export interface Attachment { id: string; filename: string; content_type: string }
export interface Message {
  id: string; conversation_id: string; role: "user" | "assistant"; content: string;
  status: "complete" | "interrupted"; created_at: string; attachments: Attachment[]; tools: ToolExecution[];
}
export interface Conversation {
  id: string; title: string; created_at: string; updated_at: string; snippet: string;
}
export interface ConversationDetail extends Conversation { summary: string; messages: Message[] }
export interface Task {
  id: string; title: string; notes: string; list_name: string; priority: "low" | "normal" | "high";
  status: "todo" | "in_progress" | "done"; due_at: string | null; completed_at: string | null; created_at: string;
}
export interface Reminder {
  id: string; text: string; remind_at: string; repeat: "none" | "daily" | "weekly";
  status: "scheduled" | "delivered" | "dismissed";
}
export interface Today { tasks: Task[]; overdue: Task[]; reminders: Reminder[]; undated: number }
export interface Memory { id: string; content: string; source: "user" | "assistant"; created_at: string }
export interface Doc {
  id: string; filename: string; content_type: string; size_bytes: number; pages: number; created_at: string;
}
export interface Integration {
  service: "gmail" | "google_calendar" | "llm"; available: boolean; connected: boolean;
  account: string; provider: string; model: string;
}
export interface Notification {
  id: string; kind: string; title: string; body: string; read: boolean; created_at: string;
}
export interface SessionInfo { id: string; device: string; created_at: string; rotated_at: string; current: boolean }

export type Entity =
  | "conversations" | "tasks" | "reminders" | "memories" | "documents" | "integrations"
  | "notifications" | "activity" | "settings";

export type LiveEvent =
  | { type: "ready" }
  | { type: "changed"; entities: Entity[] }
  | { type: "chat.started"; conversation_id: string; message: Message }
  | { type: "chat.delta"; text: string }
  | { type: "chat.tool"; tool: ToolExecution }
  | { type: "chat.done"; conversation_id: string; message: Message }
  | { type: "chat.waiting"; seconds: number }
  | { type: "chat.stopped" }
  | { type: "chat.error"; detail: string }
  | { type: "pong" };
