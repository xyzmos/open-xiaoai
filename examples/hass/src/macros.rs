#[macro_export]
macro_rules! pylog {
    ($($arg:tt)*) => {{
        println!($($arg)*);
    }};
}

