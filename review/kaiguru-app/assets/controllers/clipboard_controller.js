/*
 * This file is part of Kaiguru.
 *
 * (c) Christian Säum <Christian.Saeum@Web-SEO-Consulting.eu> - Web-SEO-Consulting.eu
 *
 * This source file is subject to the GNU Affero General Public License v3
 * that is bundled with this source code in the file LICENSE.
 */
import { Controller } from '@hotwired/stimulus';

/* stimulusFetch: 'lazy' */
export default class extends Controller {
    static targets = ['source', 'button'];

    async copy() {
        const label = this.buttonTarget.textContent;
        try {
            await navigator.clipboard.writeText(this.sourceTarget.textContent);
            this.buttonTarget.textContent = 'Kopiert';
        } catch {
            // Clipboard access needs HTTPS. Select the example so that Ctrl+C works.
            window.getSelection().selectAllChildren(this.sourceTarget);
            this.buttonTarget.textContent = 'Strg+C drücken';
        }
        setTimeout(() => { this.buttonTarget.textContent = label; }, 2000);
    }
}
