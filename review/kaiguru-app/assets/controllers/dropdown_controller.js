import { Controller } from '@hotwired/stimulus';

// Menu that opens on click. The panel is positioned with position:fixed, so the scrolling sidebar can not
// clip it. placement "end" opens to the right of the trigger (sidebar), "bottom" below it, right-aligned (top bar).
export default class extends Controller {
    static targets = ['trigger', 'menu'];
    static values = { placement: { type: String, default: 'bottom' } };

    connect() {
        this.onOutside = (event) => {
            if (!this.element.contains(event.target)) {
                this.close();
            }
        };
        this.onKey = (event) => {
            if (event.key === 'Escape') {
                this.close();
            }
        };
        this.onOtherOpened = (event) => {
            if (event.detail !== this.element) {
                this.close();
            }
        };
        document.addEventListener('click', this.onOutside);
        document.addEventListener('keydown', this.onKey);
        document.addEventListener('dropdown:opened', this.onOtherOpened);
    }

    disconnect() {
        document.removeEventListener('click', this.onOutside);
        document.removeEventListener('keydown', this.onKey);
        document.removeEventListener('dropdown:opened', this.onOtherOpened);
    }

    toggle(event) {
        event.preventDefault();
        if (this.menuTarget.hidden) {
            this.open();
        } else {
            this.close();
        }
    }

    open() {
        document.dispatchEvent(new CustomEvent('dropdown:opened', { detail: this.element }));
        const rect = this.triggerTarget.getBoundingClientRect();
        const menu = this.menuTarget;
        menu.hidden = false;
        if (this.placementValue === 'end') {
            menu.style.top = `${Math.max(8, Math.min(rect.top, window.innerHeight - menu.offsetHeight - 8))}px`;
            menu.style.left = `${rect.right + 6}px`;
            menu.style.right = 'auto';
        } else {
            menu.style.top = `${rect.bottom + 6}px`;
            menu.style.right = `${Math.max(8, window.innerWidth - rect.right)}px`;
            menu.style.left = 'auto';
        }
        this.triggerTarget.setAttribute('aria-expanded', 'true');
    }

    close() {
        this.menuTarget.hidden = true;
        this.triggerTarget.setAttribute('aria-expanded', 'false');
    }
}
