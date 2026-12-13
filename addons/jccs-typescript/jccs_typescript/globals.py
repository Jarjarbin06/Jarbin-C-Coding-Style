"""
    Built-in global names of TypeScript programs (plan 27, section 5.6): the ECMAScript globals, the common host
    globals of browsers and Node.js, and the built-in objects whose prototypes may not be modified (Google
    `#modifying-built-in-objects`). A name that no declaration of the file binds is a global (`scopes.py`); these tables
    say which globals the rules treat as known built-ins. Immutable tables only: no unit, tree or token is held here
    (plan 27, section 5.10).
"""


__all__ = [
    "BROWSER_GLOBALS",
    "BUILTIN_GLOBALS",
    "BUILTIN_OBJECTS",
    "ECMASCRIPT_CONSTRUCTORS",
    "ECMASCRIPT_ERRORS",
    "ECMASCRIPT_FUNCTIONS",
    "ECMASCRIPT_GLOBALS",
    "ECMASCRIPT_NAMESPACES",
    "ECMASCRIPT_VALUES",
    "ERROR_CLASSES",
    "HOST_ERRORS",
    "NODE_GLOBALS",
    "WRAPPER_CONSTRUCTORS",
    "is_builtin",
    "is_error_class",
]


# Built-in error classes of ECMAScript (`Error` and every standard subclass, `SuppressedError` of explicit resource
# management included).
ECMASCRIPT_ERRORS: frozenset[str] = frozenset({
    "Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError", "TypeError", "URIError",
    "SuppressedError",
})

# Error classes of the hosts (browsers and Node.js) that extend `Error`.
HOST_ERRORS: frozenset[str] = frozenset({"DOMException"})

# Every built-in error class: the classes `new` must be used with and that `throw` expects (Google
# `#instantiate-errors-using-new`, `#only-throw-errors`).
ERROR_CLASSES: frozenset[str] = ECMASCRIPT_ERRORS | HOST_ERRORS

# Wrapper constructors of the primitive types (Google `#wrapper-objects-for-primitive-types`, `#wrapper-types`).
WRAPPER_CONSTRUCTORS: frozenset[str] = frozenset({"String", "Number", "Boolean", "Symbol", "BigInt", "Object"})

# ECMAScript constructors and classes (the errors are in ECMASCRIPT_ERRORS).
ECMASCRIPT_CONSTRUCTORS: frozenset[str] = frozenset({
    "Array", "ArrayBuffer", "AsyncDisposableStack", "BigInt", "BigInt64Array", "BigUint64Array", "Boolean", "DataView",
    "Date", "DisposableStack", "FinalizationRegistry", "Float16Array", "Float32Array", "Float64Array", "Function",
    "Int8Array", "Int16Array", "Int32Array", "Iterator", "Map", "Number", "Object", "Promise", "Proxy", "RegExp", "Set",
    "SharedArrayBuffer", "String", "Symbol", "Uint8Array", "Uint8ClampedArray", "Uint16Array", "Uint32Array", "WeakMap",
    "WeakRef", "WeakSet",
}) | ECMASCRIPT_ERRORS

# ECMAScript namespace objects (no constructor).
ECMASCRIPT_NAMESPACES: frozenset[str] = frozenset({"Atomics", "Intl", "JSON", "Math", "Reflect"})

# ECMAScript global functions (`escape` and `unescape` are Annex B, non-standard for Google `#non-standard-features`).
ECMASCRIPT_FUNCTIONS: frozenset[str] = frozenset({
    "decodeURI", "decodeURIComponent", "encodeURI", "encodeURIComponent", "escape", "eval", "isFinite", "isNaN",
    "parseFloat", "parseInt", "unescape",
})

# ECMAScript global values.
ECMASCRIPT_VALUES: frozenset[str] = frozenset({"globalThis", "Infinity", "NaN", "undefined"})

# Every ECMAScript global name.
ECMASCRIPT_GLOBALS: frozenset[str] = ECMASCRIPT_CONSTRUCTORS | ECMASCRIPT_NAMESPACES | ECMASCRIPT_FUNCTIONS | ECMASCRIPT_VALUES

# Common globals of browsers (window, workers) that rules treat as known: the global objects, the console, timers,
# storage, networking and the DOM classes most code names.
BROWSER_GLOBALS: frozenset[str] = frozenset({
    "AbortController", "AbortSignal", "Blob", "BroadcastChannel", "CustomEvent", "DOMException", "Document", "Element",
    "Event", "EventSource", "EventTarget", "File", "FileReader", "FormData", "HTMLElement", "Headers", "Image",
    "IntersectionObserver", "MessageChannel", "MutationObserver", "Node", "Request", "ResizeObserver", "Response",
    "TextDecoder", "TextEncoder", "URL", "URLSearchParams", "WebSocket", "Window", "Worker", "XMLHttpRequest", "alert",
    "atob", "btoa", "cancelAnimationFrame", "clearInterval", "clearTimeout", "confirm", "console", "crypto",
    "customElements", "document", "fetch", "frames", "history", "indexedDB", "localStorage", "location", "navigator",
    "opener", "parent", "performance", "postMessage", "prompt", "queueMicrotask", "requestAnimationFrame",
    "requestIdleCallback", "screen", "self", "sessionStorage", "setInterval", "setTimeout", "structuredClone", "top",
    "window",
})

# Globals of Node.js (CommonJS module variables included).
NODE_GLOBALS: frozenset[str] = frozenset({
    "Buffer", "__dirname", "__filename", "clearImmediate", "exports", "global", "module", "process", "require",
    "setImmediate",
})

# Every global name the rules treat as a known built-in (plan 27, section 5.6).
BUILTIN_GLOBALS: frozenset[str] = ECMASCRIPT_GLOBALS | BROWSER_GLOBALS | NODE_GLOBALS | HOST_ERRORS

# Built-in objects whose properties and prototypes may not be modified (Google `#modifying-built-in-objects`): the
# ECMAScript constructors and namespaces, and the DOM classes and global objects of the browsers.
BUILTIN_OBJECTS: frozenset[str] = ECMASCRIPT_CONSTRUCTORS | ECMASCRIPT_NAMESPACES | HOST_ERRORS | frozenset({
    "Document", "Element", "Event", "EventTarget", "HTMLElement", "Node", "Window", "document", "globalThis", "window",
})


def is_builtin(name: str) -> bool:
    """
        Whether a global name is a known built-in (BUILTIN_GLOBALS). Whether the name is bound in a file is answered by
        `scopes.py` (`ScopeModel.is_global`).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for a built-in.
    """
    return name in BUILTIN_GLOBALS


def is_error_class(name: str) -> bool:
    """
        Whether a name is a built-in error class (ERROR_CLASSES).

        Parameters
        ----------
        name : str
            The name.

        Returns
        ----------
        bool
            True for `Error` and its built-in subclasses.
    """
    return name in ERROR_CLASSES
