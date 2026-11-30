/*jslint vars: true, plusplus: true, devel: true, nomen: true, regexp: true,
indent: 4, maxerr: 50 */
/*global $, window, location, CSInterface, SystemPath, themeManager*/


var csInterface = new CSInterface();

log.warn("script start");

WSRPC.DEBUG = false;
WSRPC.TRACE = false;

// get websocket server url from environment value
async function startUp(url){
    log.warn(url);
    promis = runEvalScript("getEnv('" + url + "')");

    var res = await promis;
    log.warn("res: " + res);

    promis = runEvalScript("getEnv('AYON_DEBUG')");
    var debug = await promis;
    log.warn("debug: " + debug);
    if (debug && debug.toString() == '3'){
        WSRPC.DEBUG = true;
        WSRPC.TRACE = true;
    }
    // run rest only after resolved promise
    main(res);
}

function get_extension_version(){
    /** Returns version number from extension manifest.xml **/
    log.debug("get_extension_version")
    var path = csInterface.getSystemPath(SystemPath.EXTENSION);
    log.debug("extension path " + path);

    var result = window.cep.fs.readFile(path + "/CSXS/manifest.xml");
    var version = undefined;
    if(result.err === 0){
        if (window.DOMParser) {
            const parser = new DOMParser();
            const xmlDoc = parser.parseFromString(result.data.toString(),
                                                  'text/xml');
            const children = xmlDoc.children;

            for (let i = 0; i <= children.length; i++) {
                if (children[i] &&
                children[i].getAttribute('ExtensionBundleVersion')) {
                    version =
                        children[i].getAttribute('ExtensionBundleVersion');
                }
            }
        }
    }
    return '{"result":"' + version + '"}'
}

function main(websocket_url){
    // creates connection to 'websocket_url', registers routes
    var default_url = 'ws://localhost:8096/ws/';

    if  (websocket_url == ''){
         websocket_url = default_url;
    }
    RPC = new WSRPC(websocket_url, 5000); // spin connection

    RPC.connect();

    log.warn("connected");

    RPC.addRoute('Premiere.call', function (data) {
        // Calls hostscript function 'data.function' with 'data.args'
        log.warn('Server called client route "call":', data.function);
        if (!/^[A-Za-z_$][\w$]*$/.test(data.function)) {
            return JSON.stringify(
                {"error": "Invalid function name " + data.function});
        }
        var args = (data.args || []).map(ToJSXLiteral);
        return runEvalScript(data.function + "(" + args.join(", ") + ")")
            .then(function(result){
                log.warn(data.function + ": " + result);
                return result;
            });
    });

    RPC.addRoute('Premiere.get_extension_version', function (data) {
      log.warn('Server called client route "get_extension_version":', data);
      return get_extension_version();
    });
}

/** main entry point **/
startUp("WEBSOCKET_URL");

(function () {
    'use strict';

    var csInterface = new CSInterface();


    function init() {

        themeManager.init();

        $("#btn_test").click(function () {
            csInterface.evalScript('sayHello()');
        });
    }

    init();

}());

function ToJSXLiteral(value){
    // JSON is valid ExtendScript, except U+2028/U+2029 in strings
    return JSON.stringify(value)
        .replace(/\u2028/g, "\\u2028")
        .replace(/\u2029/g, "\\u2029");
}

function runEvalScript(script) {
    // because of asynchronous nature of functions in jsx
    // this waits for response
    return new Promise(function(resolve, reject){
        csInterface.evalScript(script, resolve);
    });
}