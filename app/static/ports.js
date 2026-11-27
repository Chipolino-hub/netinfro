const ports = JSON.parse(document.querySelector("#port-data").textContent);
const selected = JSON.parse(document.querySelector("#port-selection").textContent);
const devices = [...new Map(ports.map(port => [port.device_id, port.device])).entries()];
const form = document.querySelector(".editor");
const [deviceA, portA, deviceB, portB] = ["device_a","port_a","device_b","port_b"].map(name => form.elements[name]);
function populate(select, options, value, prompt, enabled) {
    select.replaceChildren(new Option(prompt, ""), ...options.map(([id, text]) => new Option(text, id)));
    select.value = options.some(([id]) => String(id) === String(value)) ? value : "";
    select.disabled = !enabled;
}
function populatePorts(device, select, value) {
    const matches = ports.filter(p => String(p.device_id) === device.value);
    populate(select, matches.map(p => [p.id,p.name]), value, "Выберите порт", !!device.value);
}
function update() {
    populatePorts(deviceA, portA, portA.value);
    populate(deviceB, devices.filter(([id]) => String(id) !== deviceA.value), deviceB.value, "Выберите устройство", !!portA.value);
    if (!portA.value) deviceB.value = "";
    populatePorts(deviceB, portB, portB.value);
    const complete = !!portA.value && !!portB.value;
    form.querySelector("button").disabled = !complete;
    const endpoint = (d,p) => d.selectedOptions[0].text + " / " + p.selectedOptions[0].text;
    document.querySelector("#connection-preview").textContent = devices.length < 2 ? "Для соединения нужны свободные порты на двух разных устройствах." :
        complete ? endpoint(deviceA,portA) + " ↔ " + endpoint(deviceB,portB) : "Выберите оба конца соединения.";
}
populate(deviceA, devices, selected.device_a, "Выберите устройство", true);
populatePorts(deviceA, portA, selected.port_a);
update();
deviceB.value = selected.device_b || "";
populatePorts(deviceB, portB, selected.port_b);
update();
for (const select of [deviceA,portA,deviceB,portB]) select.addEventListener("change", update);
