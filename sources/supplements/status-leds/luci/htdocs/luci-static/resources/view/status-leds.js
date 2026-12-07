'use strict';
'require view';
'require form';
'require uci';
'require fs';

return view.extend({
    load: function() {
        return Promise.all([
            uci.load('status-leds'),
            fs.exec_direct('/usr/sbin/status-leds-status', []).catch(function() { return ''; })
        ]);
    },
    render: function(data) {
        var m = new form.Map('status-leds', _('Status LEDs'),
            _('Build your own conditions and combine them into ordered LED rules. ' +
              'Rules are evaluated from top to bottom; the first matching rule for each LED wins. ' +
              'The package does not change OpenWrt system LED settings permanently.'));

        var main = m.section(form.NamedSection, 'main', 'settings', _('General'));
        var enabled = main.option(form.Flag, 'enabled', _('Enable LED policies'),
            _('When off, the router restores its existing OpenWrt LED triggers.'));
        enabled.default = '0';
        enabled.rmempty = false;
        var interval = main.option(form.Value, 'interval', _('Refresh interval (seconds)'),
            _('Shorter intervals react faster but use more CPU. Hardware blinking continues independently between checks.'));
        interval.datatype = 'range(5,60)';
        interval.default = '15';
        interval.rmempty = false;

        var conditions = m.section(form.GridSection, 'condition', _('Custom conditions'),
            _('Define any number of named tests. Service and network read from procd/ubus; ' +
              'UCI reads a configuration value; CAKE health reads the on-demand health command; ' +
              'Custom calls a separately installed root-owned check under /etc/status-leds/checks/. ' +
              'Missing data never satisfies a condition.'));
        conditions.anonymous = true;
        conditions.addremove = true;
        conditions.sortable = true;
        var name = conditions.option(form.Value, 'name', _('Description'));
        name.placeholder = _('AdGuard is running');
        var kind = conditions.option(form.ListValue, 'kind', _('Read from'));
        kind.value('service', _('Service running'));
        kind.value('health', _('CAKE autorate health'));
        kind.value('network', _('Network interface up'));
        kind.value('traffic', _('Live WAN traffic (Mbps)'));
        kind.value('uci', _('UCI configuration value'));
        kind.value('constant', _('Constant'));
        kind.value('custom', _('Custom check script'));
        kind.default = 'service';
        kind.rmempty = false;
        var target = conditions.option(form.Value, 'target', _('Target'),
            _('Examples: adguardhome, cake-autorate, wan, cake-autorate.primary.enabled, or a custom check. ' +
              'For traffic: wan:rx is download, wan:tx upload, wan:total both. WAN is the only traffic source so sampling stays lightweight.'));
        target.rmempty = false;
        target.value('wan:rx', _('WAN download usage (Mbps)'));
        target.value('wan:tx', _('WAN upload usage (Mbps)'));
        target.value('wan:total', _('WAN download + upload (Mbps)'));
        var operator = conditions.option(form.ListValue, 'operator', _('Compare'));
        [['eq', '='], ['ne', '≠'], ['gt', '>'], ['ge', '≥'], ['lt', '<'], ['le', '≤']].forEach(function(x) {
            operator.value(x[0], x[1]);
        });
        operator.default = 'eq';
        var expected = conditions.option(form.Value, 'expected', _('Expected value'),
            _('Service/network: 1 when up. CAKE health: healthy, degraded, broken or disabled. ' +
              'WAN traffic: integer threshold in Mbps, e.g. 15 or 100; measured over the refresh interval.'));
        expected.default = '1';
        expected.rmempty = false;
        var negate = conditions.option(form.Flag, 'negate', _('Invert this result (NOT)'),
            _('Works only when the source returned a known value. Missing services or failed checks never count as a match.'));
        negate.default = '0';

        var rules = m.section(form.GridSection, 'rule', _('LED rules — ordered priority'),
            _('Choose the RGB group for a combined color or an individual LED. Add one or more conditions, including inverted tests. ' +
              'All requires every condition; Any requires at least one. ' +
              'If no rule matches, this package turns its claimed LED off.'));
        rules.anonymous = true;
        rules.addremove = true;
        rules.sortable = true;
        var label = rules.option(form.Value, 'name', _('Rule label'));
        label.placeholder = _('Healthy services');
        var physical = rules.option(form.Value, 'led', _('LED name'),
            _('Choose an LED available under /sys/class/leds. On JIDU 6111: green:status, blue:status, red:status.'));
        physical.value('rgb:status', _('RGB status group (combined color)'));
        ['green:status', 'blue:status', 'red:status'].forEach(function(x) { physical.value(x, x); });
        physical.rmempty = false;
        var color = rules.option(form.ListValue, 'color', _('RGB color when matched'),
            _('Sets all three channels together. Static LEDs support combinations of red, green and blue, not arbitrary hex colors.'));
        ['red','green','blue','yellow','cyan','magenta','white','off'].forEach(function(c) { color.value(c, _(c[0].toUpperCase() + c.slice(1))); });
        color.default = 'green';
        color.depends('led', 'rgb:status');
        var active = rules.option(form.Flag, 'enabled', _('Active'));
        active.default = '1';
        var logic = rules.option(form.ListValue, 'logic', _('Conditions match'));
        logic.value('all', _('All conditions'));
        logic.value('any', _('Any condition'));
        logic.default = 'all';
        var links = rules.option(form.DynamicList, 'condition', _('Condition references'),
            _('Use the IDs of conditions defined above. Save a newly added condition to see it here.'));
        uci.sections('status-leds', 'condition').forEach(function(c) {
            links.value(c['.name'], (c.name || c['.name']) + ' (' + c['.name'] + ')');
        });
        var mode = rules.option(form.ListValue, 'mode', _('LED behavior'));
        mode.value('solid', _('Solid on'));
        mode.value('blink', _('Blink'));
        mode.value('heartbeat', _('Heartbeat'));
        mode.value('off', _('Off'));
        mode.default = 'solid';
        mode.rmempty = false;
        var on = rules.option(form.Value, 'on_ms', _('Blink on (ms)'));
        on.datatype = 'range(50,5000)';
        on.default = '250';
        on.depends('mode', 'blink');
        var off = rules.option(form.Value, 'off_ms', _('Blink off (ms)'));
        off.datatype = 'range(50,5000)';
        off.default = '750';
        off.depends('mode', 'blink');

        return m.render().then(function(node) {
            var state = E('pre', { 'class': 'cbi-section', 'style': 'white-space:pre-wrap' },
                data[1] || _('Local LED status unavailable. The rule editor can still be used.'));
            return E('div', {}, [
                E('div', { 'class': 'cbi-section' }, [
                    E('h3', {}, _('Currently applied LED status')),
                    state,
                    E('p', { 'class': 'description' }, _(
                        'Status is read-only and reflects the last poll. Save & Apply to reload rules. ' +
                        'The default configuration is disabled, so installation does not change any LED.'))
                ]),
                node
            ]);
        });
    }
});
