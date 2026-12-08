// Ask Playwright's own runner to cancel, so its test/server cleanup can run.
// No operating-system process names or browser-supplied commands are used.
const fs = require('node:fs');
const path = require('node:path');
class StopReporter {
  constructor() {
    this.summary = { tests: 0, failures: 0, errors: 0, skipped: 0 };
    this.sent = false;
  }
  onBegin() {
    this.timer = setInterval(() => this.check(), 250);
    this.timer.unref();
  }
  check() {
    const marker = process.env.DERMASOUL_DASHBOARD_STOP_FILE;
    if (!this.sent && marker && fs.existsSync(marker) && process.listenerCount('SIGINT')) {
      this.sent = true;
      process.emit('SIGINT');
    }
  }
  onTestEnd(test, result) {
    this.summary.tests++;
    if (result.status === 'skipped') this.summary.skipped++;
    else if (['failed', 'timedOut'].includes(result.status) && result.status !== test.expectedStatus) this.summary.failures++;
  }
  onError() { this.summary.errors++; }
  onEnd(result) {
    clearInterval(this.timer);
    const marker = process.env.DERMASOUL_DASHBOARD_STOP_FILE;
    if (marker) fs.writeFileSync(path.join(path.dirname(marker), 'browser-summary.json'), JSON.stringify({
      ...this.summary, stopped: this.sent || result.status === 'interrupted',
      passed: result.status === 'passed', model_accuracy_measured: false,
    }, null, 2));
  }
  onExit() { clearInterval(this.timer); }
}
module.exports = StopReporter;
