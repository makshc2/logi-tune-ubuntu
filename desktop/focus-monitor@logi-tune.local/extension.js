import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const xml = `<node><interface name="ua.local.LogiTune.Focus">
    <method name="GetMonitor"><arg direction="out" type="i" name="x"/>
    <arg direction="out" type="i" name="y"/></method>
</interface></node>`;

export default class FocusMonitor extends Extension {
    enable() {
        this.service = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this.service.export(Gio.DBus.session, '/ua/local/LogiTune/Focus');
    }

    GetMonitor() {
        const workspace = global.workspace_manager.get_active_workspace();
        const win = global.display.focus_window ??
            global.display.get_tab_list(Meta.TabList.NORMAL_ALL, workspace)[0];
        const index = win?.get_monitor() ?? global.display.get_primary_monitor();
        const rect = global.display.get_monitor_geometry(index);
        return [rect.x + Math.floor(rect.width / 2), rect.y + Math.floor(rect.height / 2)];
    }

    disable() {
        this.service.unexport();
        this.service = null;
    }
}
