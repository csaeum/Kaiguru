import { Controller } from '@hotwired/stimulus';

// Tab bar without page reload. The active tab lives in the URL hash (#tab-qa), so links keep working.
export default class extends Controller {
    static targets = ['tab', 'panel'];
    static values = { default: String };

    connect() {
        this.onHashChange = () => this.activate(this.fromHash() ?? this.defaultValue, false);
        window.addEventListener('hashchange', this.onHashChange);
        this.onHashChange();
    }

    disconnect() {
        window.removeEventListener('hashchange', this.onHashChange);
    }

    select(event) {
        event.preventDefault();
        this.activate(event.currentTarget.dataset.name, true);
    }

    fromHash() {
        const name = window.location.hash.replace(/^#tab-/, '');
        return this.panelTargets.some((panel) => panel.dataset.name === name) ? name : null;
    }

    activate(name, updateHash) {
        this.tabTargets.forEach((tab) => tab.setAttribute('aria-selected', String(tab.dataset.name === name)));
        this.panelTargets.forEach((panel) => panel.classList.toggle('hidden', panel.dataset.name !== name));
        if (updateHash) {
            history.replaceState(null, '', `#tab-${name}`);
        }
    }
}
