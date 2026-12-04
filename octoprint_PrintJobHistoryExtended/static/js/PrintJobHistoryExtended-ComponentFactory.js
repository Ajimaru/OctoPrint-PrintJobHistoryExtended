/**
 * Small UI components for Print Job History Extended: the date and time pickers.
 *
 * Author: Ajimaru, based on work of OllisGit
 * License: AGPLv3
 */

/**
 * Creates UI components bound to knockout.
 *
 * @constructor
 * @param {string} [pluginId] - Plugin identifier.
 */
function PrintJobComponentFactory(pluginId) {
    "use strict";

    this.pluginId = pluginId;
    this.COMPONENT_PREFIX = "component_";

    ////////////////////////////////////////////////////////////////////////////////////////////////// DATETIME - PICKER
    /**
     * Turns an input inside an `input-append` block into a date (and time) picker; the
     * `add-on` icon next to it opens the picker.
     *
     * @param {string} elementId - Id of the input.
     * @param {boolean} [showTimePicker=true] - Pick a time as well as a date.
     * @returns {{currentDateTime: Function, isEnabled: Function, datePicker: Object}} Picker
     *     state; isEnabled(false) keeps the icon from opening it.
     */
    this.createDateTimePicker = function (elementId, showTimePicker) {
        // the default must be set here, not only in the branches below: an explicit "true"
        // matches neither of them, and without a declaration the format was read from
        // whatever the previously created picker had left in the global scope
        var dateTimeFormat = "d.m.Y H:i";

        if (showTimePicker == null) {
            showTimePicker = true;
        }
        if (showTimePicker == false) {
            dateTimeFormat = "d.m.Y";
        }

        var elementSelector = "#" + elementId;
        // Build default widget
        var datePicker = $(elementSelector).datetimepicker({
            format: dateTimeFormat,
            closeOnDateSelect: true,
            closeOnTimeSelect: false,
            timepicker: showTimePicker,
            weeks: true
        });

        $($(elementSelector).parent().find("span[class=add-on]")[0]).on(
            "click",
            function () {
                if (componentViewModel.isEnabled() == true) {
                    $(elementSelector).datetimepicker("show");
                }
            }
        );

        // sync: jquery -> observable

        var componentViewModel = {
            currentDateTime: ko.observable(),
            isEnabled: ko.observable(true),
            datePicker: datePicker
        };

        return componentViewModel;
    };

    /**
     * Registers a demo knockout component; not used by the plugin.
     *
     * @param {string} name - Suffix of the component name.
     * @returns {Object} View model of the component.
     */
    this.createHelloWorldComponent = function (name) {
        var componentName = this.COMPONENT_PREFIX + "printstatusselection-" + name;

        var componentViewModel = {
            hello: ko.observable("World")
        };

        var componentTemplate = "<b>Hello <span data-bind='text: hello'></span></b>";

        ko.components.register(componentName, {
            viewModel: {instance: componentViewModel},
            template: componentTemplate
        });
        return componentViewModel;
    };
}
