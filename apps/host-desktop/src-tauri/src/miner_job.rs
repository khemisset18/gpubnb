//! Windows group holding a miner and everything it starts. A script may start several miners, or one
//! again and again: closing the group ends them all, even when the application itself crashes.

use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::process::Child;
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};

#[derive(Debug)]
pub struct MinerJob(#[allow(dead_code)] OwnedHandle);

impl MinerJob {
    #[allow(unsafe_code)]
    pub fn holding(child: &Child) -> Option<Self> {
        // SAFETY: the handle is checked before it is owned, and the structure outlives the call
        // that reads it with its exact size.
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return None;
            }
            let job = OwnedHandle::from_raw_handle(handle.cast());
            let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ready = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                std::ptr::from_ref(&limits).cast(),
                std::mem::size_of_val(&limits) as u32,
            ) != 0
                && AssignProcessToJobObject(handle, child.as_raw_handle().cast()) != 0;
            ready.then_some(Self(job))
        }
    }
}
