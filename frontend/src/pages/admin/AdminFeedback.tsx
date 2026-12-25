import { FeedbackResults } from "../../components/FeedbackResults";

/** /admin/feedback */
export function AdminFeedback() {
  return (
    <FeedbackResults
      title="Root cause feedback"
      about="What people say once they know the real cause. Only admins see this page."
    />
  );
}
