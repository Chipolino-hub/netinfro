// Optional real-browser acceptance test. Uses only netinfra_test.
const { chromium } = require("playwright-core");
const { spawn, execFileSync } = require("node:child_process");
const { existsSync } = require("node:fs");
const { createInterface } = require("node:readline");
const { once } = require("node:events");
const { randomUUID, randomInt } = require("node:crypto");
const assert = require("node:assert/strict");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
process.chdir(root);
process.loadEnvFile(".env");
const python = path.join(root, ".venv/Scripts/python.exe");
const env = {...process.env, DB_NAME: "netinfra_test", PYTHONIOENCODING: "utf-8"};
const start = [
  "from waitress import create_server", "from app import create_app",
  "server=create_server(create_app(),host='127.0.0.1',port=0)",
  "print(server.effective_port,flush=True)", "server.run()"
].join("\n");

async function test() {
  const server = spawn(python, ["-c", start], {env, stdio:["ignore","pipe","inherit"], windowsHide:true});
  const first = createInterface({input:server.stdout});
  let browser;
  try {
    const [port] = await Promise.race([once(first,"line"), once(server,"exit").then(() => {throw Error("Не запустился Waitress")})]);
    const url = "http://127.0.0.1:"+port;
    const executablePath = [process.env.CHROME_PATH,"C:/Program Files/Google/Chrome/Application/chrome.exe",
      "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find(p => p && existsSync(p));
    browser = await chromium.launch({executablePath,headless:true});
    const page = await browser.newPage({viewport:{width:1366,height:900}});
    page.setDefaultTimeout(7000);
    await page.goto(url+"/login");
    await page.getByLabel("Логин").fill("admin");
    await page.getByLabel("Пароль").fill(process.env.DEMO_ADMIN_PASSWORD);
    await page.getByRole("button",{name:"Войти"}).click();
    await page.getByRole("heading",{name:"Обзор инфраструктуры"}).waitFor();
    async function capture(name) {
      if (!process.env.NETINFRA_SCREENSHOTS) return;
      const dir = path.resolve(process.env.NETINFRA_SCREENSHOTS);
      require("node:fs").mkdirSync(dir,{recursive:true});
      await page.screenshot({path:path.join(dir,name+".png"),fullPage:true});
    }
    await capture("overview");
    const link = (name) => page.getByRole("link",{name,exact:true}).first().click();
    async function submit(name) {
      await page.getByRole("button",{name,exact:true}).click();
      const failure = page.getByRole("heading",{name:"Операция не выполнена"});
      if (await failure.count()) throw Error(name+": "+await page.locator("main p").last().innerText());
      await page.getByRole("status").filter({hasText:"Изменения сохранены"}).waitFor();
      return Number(new URL(page.url()).pathname.split("/").at(-1));
    }
    const input = (key) => page.locator('[name="'+key+'"]');
    const tag = randomUUID().slice(0,12);
    const inventory = "WEB-"+tag;
    await link("Добавить устройство");
    await input("inventory_number").fill(inventory);
    await input("name").fill("Резервный коммутатор лабораторного корпуса "+tag);
    const device = await submit("Добавить устройство");
    const deviceUrl = page.url();
    await link("Интерфейсы");
    await link("Добавить интерфейс");
    await input("name").fill("eth0");
    const iface = await submit("Добавить интерфейс");
    await link("Оборудование");
    await link("Добавить устройство");
    await input("inventory_number").fill(inventory+"-B");
    await input("name").fill("Второй узел "+tag);
    const secondDevice = await submit("Добавить устройство");
    await link("Интерфейсы");
    await link("Добавить интерфейс");
    await input("name").fill("eth0");
    const peer = await submit("Добавить интерфейс");
    await page.goto(url+"/card/interfaces/"+iface);
    await link("Соединить порты");
    await page.waitForFunction(() => document.querySelector('[name="device_a"]')?.options.length > 1);
    assert.equal(await input("device_a").inputValue(),String(device));
    assert.equal(await input("port_a").inputValue(),String(iface));
    assert.equal(await input("device_b").locator('option[value="'+device+'"]').count(),0);
    await input("device_b").selectOption(String(secondDevice));
    await input("port_b").selectOption(String(peer));
    await input("medium").fill("Витая пара");
    await capture("connection");
    const stale = await page.locator("form.editor").evaluate(f=>Object.fromEntries(new FormData(f)));
    await submit("Соединить порты");
    const conflict = await page.request.post(url+"/action/connect_ports",{form:stale});
    assert.equal(conflict.status(),409);
    assert.ok((await conflict.text()).includes("Витая пара"));
    await link("Сеть");
    await link("Подсети");
    await link("Добавить подсеть");
    const octet = randomInt(256);
    const host = 4*randomInt(64);
    const base = "198."+randomInt(18,20)+"."+octet+".";
    await input("name").fill("Тест "+tag);
    await input("network").fill(base+host+"/30");
    const net = await submit("Добавить подсеть");
    await link("Сеть");
    await link("IP-адреса");
    await link("Назначить адрес");
    await input("subnet_id").selectOption(String(net));
    await input("interface_id").selectOption(String(iface));
    await input("address").fill(base+(host+1));
    await submit("Назначить адрес");
    await page.goto(url+"/list/addresses?q="+encodeURIComponent(base+(host+1))+"&subnet_id="+net);
    assert.equal(await page.locator("tbody tr").count(),1);
    assert.ok((await page.locator("tbody").innerText()).includes(inventory));
    await page.goto(url+"/list/addresses?q="+encodeURIComponent(base)+"&subnet_id="+net);
    assert.ok((await page.locator("tbody").innerText()).includes(inventory));
    await page.goto(url+"/list/devices?q="+inventory);
    await link(inventory);
    assert.equal(page.url(),deviceUrl);
    assert.ok((await page.locator(".port-grid").innerText()).includes("Подключён"));
    await capture("device");
    await page.setViewportSize({width:375,height:812});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await capture("mobile");
    await page.setViewportSize({width:1366,height:900});
    await page.locator(".tabs").getByRole("link",{name:"Заявки"}).click();
    await link("Создать заявку");
    await input("title").fill("Осмотр "+tag);
    await input("description").fill("Проверить линию");
    const request = await submit("Создать заявку");
    const requestUrl = page.url();
    await link("Взять себе");
    await submit("Взять себе");
    await link("Начать работу");
    await submit("Начать работу");
    await link("Выполненные работы");
    await link("Записать работу");
    await input("duration_minutes").fill("12");
    await input("description").fill("Проверена маркировка");
    await input("result").fill("Исправно");
    await submit("Записать работу");
    await page.goto(requestUrl);
    await capture("request");
    await link("Закрыть заявку");
    await input("resolution").fill("Проверка завершена");
    await submit("Закрыть заявку");
    await link("История");
    assert.ok(await page.locator("tbody tr").count()>=6);
    await page.goto(deviceUrl+"?tab=history");
    assert.ok(await page.locator("tbody tr").count()>=9);
    await link("Отчёты");
    await input("kind").selectOption("summary");
    await page.getByRole("button",{name:"Сформировать"}).click();
    await page.getByRole("heading",{name:"Обслуживание устройств"}).waitFor();
    const download = page.waitForEvent("download");
    await link("Скачать CSV");
    assert.equal((await download).suggestedFilename(),"netinfra-summary.csv");
    await page.goto(url+"/list/devices?q=missing-"+tag);
    assert.ok((await page.locator("tbody").innerText()).includes("Записей нет"));
    for(const [login,key] of [["engineer","ENGINEER"],["observer","OBSERVER"]]){
      await page.getByRole("button",{name:"Выйти"}).click();
      await page.getByLabel("Логин").fill(login);
      await page.getByLabel("Пароль").fill(process.env["DEMO_"+key+"_PASSWORD"]);
      await page.getByRole("button",{name:"Войти"}).click();
      await page.goto(deviceUrl);
      assert.ok((await page.locator(".port-grid").innerText()).includes("Подключён"));
      assert.equal(await page.getByRole("link",{name:"Добавить интерфейс"}).count(),login==="engineer"?1:0);
      assert.equal((await page.goto(url+"/list/users")).status(),403);
    }
    const verify = [
      "import os,sys,psycopg", "from app.config import database_config", "from app.services.database import sign_in",
      "c=psycopg.connect(**database_config('runtime','netinfra_test'))",
      "token=sign_in('observer',os.environ['DEMO_OBSERVER_PASSWORD'],database_config('runtime','netinfra_test'))",
      "c.execute(\"SELECT set_config('netinfra.session_token',%s,true)\",(str(token),))",
      "r=c.execute('SELECT status,minutes,device_id FROM report.v_request_list WHERE id=%s',(sys.argv[1],)).fetchone()",
      "assert r==('closed',12,int(sys.argv[2])),r",
      "assert c.execute('SELECT count(*) FROM report.v_ip_assignments WHERE device_id=%s',(r[2],)).fetchone()[0]==1",
      "assert c.execute('SELECT count(*) FROM report.v_active_connections WHERE %s IN (device_a,device_b)',(r[2],)).fetchone()[0]==1",
      "c.close()"
    ].join("\n");
    execFileSync(python,["-c",verify,String(request),String(device)],{env,windowsHide:true});
    console.log("OK: Chromium / Waitress / PostgreSQL; device "+device+", request "+request+", 12 minutes");
  } finally {
    try { if (browser) await browser.close(); }
    finally { first.close(); server.kill(); }
  }
}
test().catch(err=>{console.error(err);process.exitCode=1});
