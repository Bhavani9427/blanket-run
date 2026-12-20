import type { AuthUser } from "../../auth/AuthContext";
import {
  VolunteerTasksPanel,
  type VolunteerSectionId,
} from "../VolunteerTasksPanel";

interface VolunteerPortalProps {
  user?: AuthUser | null;
  activeSection?: VolunteerSectionId;
  onSelectSection?: (section: VolunteerSectionId) => void;
}

export function VolunteerPortal({
  user,
  activeSection,
  onSelectSection,
}: VolunteerPortalProps) {
  return (
    <VolunteerTasksPanel
      user={user}
      activeSection={activeSection}
      onSelectSection={onSelectSection}
    />
  );
}
