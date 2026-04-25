export type Status = {
  running: boolean;
  last_scrape_started_at: string | null;
  last_scrape_finished_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
  last_duration_ms: number | null;
  interval_seconds: number;
  next_run_at?: string | null;
};

export type RawRow = {
  ID: string;
  Title: string;
  Description: string;
  "Website Link": string;
  "Article Link": string;
  "Photo Link": string;
  CreatedAt: string;
};

export type ProcessedRow = {
  ID: string;
  "Original Title": string;
  "Rewritten Title": string;
  "Original Description": string;
  "Rewritten Description": string;
  "Source Website": string;
  "Article Link": string;
  CreatedAt: string;
};

