import { Controller } from '@hotwired/stimulus';

// Collapses and expands the icon rail. The state lives on <html> (so a small script can set it before
// the first paint) and in localStorage, the same key as in the old cf-review.
export default class extends Controller {
    toggle() {
        const expanded = document.documentElement.classList.toggle('sidebar-expanded');
        try {
            localStorage.setItem('cfSidebarExpanded', expanded ? '1' : '0');
        } catch (e) {
            // Private window or blocked storage: the rail simply starts collapsed next time.
        }
    }
}
