use crate::mining_configuration::{MiningConfiguration, MiningLaunchSpec};
use crate::mining_configuration_commands::MiningConfigurationCommands;
use crate::mining_configuration_store::MiningConfigurationView;
use std::sync::Mutex;

#[derive(Debug)]
pub struct MiningConfigurationState {
    commands: Mutex<MiningConfigurationCommands>,
    initialization_error: Option<&'static str>,
}

impl Default for MiningConfigurationState {
    fn default() -> Self {
        match MiningConfigurationCommands::persistent_default() {
            Ok(commands) => Self {
                commands: Mutex::new(commands),
                initialization_error: None,
            },
            Err(error) => Self {
                commands: Mutex::new(MiningConfigurationCommands::in_memory()),
                initialization_error: Some(error),
            },
        }
    }
}

impl MiningConfigurationState {
    pub fn in_memory() -> Self {
        Self {
            commands: Mutex::new(MiningConfigurationCommands::in_memory()),
            initialization_error: None,
        }
    }

    fn ensure_initialized(&self) -> Result<(), &'static str> {
        self.initialization_error.map_or(Ok(()), Err)
    }

    pub fn get(&self) -> Result<MiningConfigurationView, &'static str> {
        self.ensure_initialized()?;
        self.commands
            .lock()
            .map_err(|_| "mining_configuration_state_unavailable")?
            .get()
    }

    pub fn save(
        &self,
        expected_revision: u64,
        configuration: MiningConfiguration,
    ) -> Result<MiningConfigurationView, &'static str> {
        self.ensure_initialized()?;
        self.commands
            .lock()
            .map_err(|_| "mining_configuration_state_unavailable")?
            .save(expected_revision, configuration)
    }

    pub fn test_connection(
        &self,
        expected_revision: u64,
    ) -> Result<MiningConfigurationView, &'static str> {
        self.ensure_initialized()?;
        let pool_url = {
            let commands = self
                .commands
                .lock()
                .map_err(|_| "mining_configuration_state_unavailable")?;
            let view = commands.get()?;
            if view.revision != expected_revision {
                return Err("mining_configuration_revision_conflict");
            }
            view.configuration
                .and_then(|configuration| configuration.custom_pool_url)
                .ok_or("custom_pool_url_required")?
        };

        self.commands
            .lock()
            .map_err(|_| "mining_configuration_state_unavailable")?
            .test_connection(expected_revision, &pool_url)
    }

    pub fn clear(&self, expected_revision: u64) -> Result<MiningConfigurationView, &'static str> {
        self.ensure_initialized()?;
        self.commands
            .lock()
            .map_err(|_| "mining_configuration_state_unavailable")?
            .clear(expected_revision)
    }

    pub fn require_ready(&self) -> Result<(), &'static str> {
        self.require_ready_launch_spec().map(|_| ())
    }

    pub fn require_ready_launch_spec(&self) -> Result<MiningLaunchSpec, &'static str> {
        self.ensure_initialized()?;
        self.commands
            .lock()
            .map_err(|_| "mining_configuration_state_unavailable")?
            .require_ready()
    }
}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
pub fn mining_configuration_get(
    state: tauri::State<'_, MiningConfigurationState>,
) -> Result<MiningConfigurationView, &'static str> {
    state.get()
}

#[cfg(not(feature = "desktop-runtime"))]
#[allow(dead_code)]
pub fn mining_configuration_get() {}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
pub fn mining_configuration_save(
    expected_revision: u64,
    configuration: MiningConfiguration,
    state: tauri::State<'_, MiningConfigurationState>,
) -> Result<MiningConfigurationView, &'static str> {
    state.save(expected_revision, configuration)
}

#[cfg(not(feature = "desktop-runtime"))]
#[allow(dead_code)]
pub fn mining_configuration_save() {}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
pub fn mining_configuration_test_connection(
    expected_revision: u64,
    state: tauri::State<'_, MiningConfigurationState>,
) -> Result<MiningConfigurationView, &'static str> {
    let view = state.test_connection(expected_revision)?;
    let backup = view
        .configuration
        .as_ref()
        .and_then(|configuration| configuration.backup_pool_url.as_deref());
    if let Some(backup) = backup {
        // Only told to the owner who tests: mining works with the first pool alone.
        crate::mining_pool_probe::probe_pool_connection(backup, 0)
            .map_err(|_| "mining_backup_pool_unreachable")?;
    }
    Ok(view)
}

#[cfg(not(feature = "desktop-runtime"))]
#[allow(dead_code)]
pub fn mining_configuration_test_connection() {}

#[cfg(feature = "desktop-runtime")]
#[tauri::command(async)]
pub fn mining_configuration_clear(
    expected_revision: u64,
    state: tauri::State<'_, MiningConfigurationState>,
) -> Result<MiningConfigurationView, &'static str> {
    state.clear(expected_revision)
}

#[cfg(not(feature = "desktop-runtime"))]
#[allow(dead_code)]
pub fn mining_configuration_clear() {}
