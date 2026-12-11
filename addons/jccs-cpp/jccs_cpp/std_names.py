"""
    Names of the standard library (and of the C library headers C++ includes) that the parser treats as types or as
    templates (plan 24, section 5.4): the parser has no access to the headers, so these lists decide the declaration or
    expression ambiguity for the names every project uses. Names are unqualified: `std::vector` and `vector` (after a
    using-directive) are both found through `vector`.
"""


__all__ = ["STD_TEMPLATES", "STD_TYPES"]


# Class templates, alias templates and variable templates of the standard library.
STD_TEMPLATES: frozenset[str] = frozenset({
    "allocator", "array", "atomic", "atomic_ref", "basic_ostream", "basic_istream", "basic_string",
    "basic_string_view", "bitset", "complex", "conditional_t", "decay_t", "deque", "duration",
    "enable_if", "enable_if_t", "expected", "flat_map", "flat_set", "forward_list", "function", "future", "hash",
    "initializer_list", "integral_constant", "is_base_of_v", "is_convertible_v", "is_integral_v", "is_same",
    "is_same_v", "list", "lock_guard", "make_shared", "make_unique", "map", "mdspan", "multimap", "multiset",
    "numeric_limits", "optional", "pair", "priority_queue", "promise", "queue", "remove_cv_t", "remove_reference_t",
    "scoped_lock", "set", "shared_future", "shared_lock", "shared_ptr", "span", "stack", "time_point", "tuple",
    "underlying_type_t", "unique_lock", "unique_ptr", "unordered_map", "unordered_multimap", "unordered_multiset",
    "unordered_set", "valarray", "variant", "vector", "weak_ptr", "static_pointer_cast", "dynamic_pointer_cast",
    "declval", "basic_regex", "char_traits", "coroutine_handle", "generator", "ratio",
    "reference_wrapper", "iterator_traits", "conditional", "decay", "remove_cv", "remove_reference", "type_identity",
    "type_identity_t", "invoke_result_t", "result_of", "common_type_t", "unexpected", "move_only_function",
    "basic_format_string", "format_string", "bit_cast",
})

# Types of the standard library and of the C library: classes, aliases and the fixed-width integer types.
STD_TYPES: frozenset[str] = frozenset({
    "string", "wstring", "u8string", "u16string", "u32string", "string_view", "wstring_view", "u8string_view",
    "ostream", "istream", "iostream", "ostringstream", "istringstream", "stringstream", "ofstream", "ifstream",
    "fstream", "streambuf", "ios", "ios_base", "exception", "runtime_error", "logic_error", "invalid_argument",
    "out_of_range", "length_error", "domain_error", "range_error", "overflow_error", "underflow_error", "bad_alloc",
    "bad_cast", "bad_function_call", "system_error", "error_code", "error_category", "thread", "jthread", "mutex",
    "recursive_mutex", "shared_mutex", "timed_mutex", "condition_variable", "once_flag", "nullptr_t", "byte",
    "size_t", "ssize_t", "ptrdiff_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "max_align_t", "int8_t",
    "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "int_least8_t", "int_least16_t",
    "int_least32_t", "int_least64_t", "uint_least8_t", "uint_least16_t", "uint_least32_t", "uint_least64_t",
    "int_fast8_t", "int_fast16_t", "int_fast32_t", "int_fast64_t", "uint_fast8_t", "uint_fast16_t", "uint_fast32_t",
    "uint_fast64_t", "FILE", "time_t", "clock_t", "va_list", "fpos_t", "div_t", "ldiv_t", "wint_t", "mbstate_t",
    "regex", "smatch", "cmatch", "random_device", "mt19937", "mt19937_64",
    "default_random_engine", "nanoseconds", "microseconds", "milliseconds", "seconds", "minutes", "hours",
    "steady_clock", "system_clock", "high_resolution_clock", "type_info", "type_index", "nothrow_t", "align_val_t",
    "source_location", "stop_token", "stop_source", "strong_ordering", "weak_ordering", "partial_ordering",
    "monostate", "nullopt_t", "in_place_t", "any", "locale", "memory_order", "atomic_flag", "latch", "barrier",
    "counting_semaphore", "binary_semaphore", "stacktrace", "suspend_always", "suspend_never", "true_type",
    "false_type", "error_condition", "errc", "float_t", "double_t", "sig_atomic_t", "wctype_t", "tm", "lconv",
})
