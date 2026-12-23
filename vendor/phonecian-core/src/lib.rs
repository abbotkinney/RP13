//! Phonecian protocol primitives.
//!
//! Wire parsing remains separate from authenticated discovery state. Cryptographic
//! constructions use established libraries and are not a substitute for review.

pub mod advertisement_transfer;
pub mod anti_entropy;
pub mod authenticated_discovery;
pub mod call_ledger;
pub mod call_reply;
pub mod discovery;
pub mod durable_discovery;
pub mod durable_oscar;
pub mod durable_resource_registry;
pub mod evidence;
pub mod inventory_protocol;
pub mod inventory_session;
pub mod ip_adapter;
pub mod peer_exchange;
pub mod peer_handshake;
pub mod reference_call;
pub mod reference_loop;
pub mod reference_policy;
pub mod reference_registry;
pub mod replay_store;
pub mod resource;
pub mod resource_manifest;
pub mod resource_registry;
pub mod resource_resolution;
pub mod resource_supervisor;
pub mod route_resolution;
pub mod self_reference;
pub mod store_forward;
pub mod time;
pub mod work_scheduler;
