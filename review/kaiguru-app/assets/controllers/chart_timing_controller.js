import { Controller } from '@hotwired/stimulus';

// Measures how long the browser needs from page start to the finished chart.
export default class extends Controller {
    static targets = ['result'];

    connect() {
        this.element.addEventListener('chartjs:connect', () => {
            requestAnimationFrame(() => {
                const ms = performance.now();
                this.resultTarget.textContent = `${Math.round(ms)} ms seit Seitenstart`;
            });
        }, { once: true });
    }
}
