//! Concrete wrappers around the existing Venice Bridge protocol state machines.
//! Platform BLE code executes returned actions; this crate does not own a BLE stack or LoRa MAC.
use crate::venice::{node_link::{Action,Config,NodeLink,State,SendError},meshcore::{McAction,McConfig,McEvent,McLink,McSendError,McState}};
use crate::venice::wire::RxPacket;
use crate::adapters::{BoundaryError,PacketBoundary};
use crate::adapter::AdapterCapabilities;
use crate::adapters::{GatewayBoundary,InboundEvent,OutboundRequest};
use std::time::{SystemTime,UNIX_EPOCH};

#[derive(Debug,Clone,PartialEq,Eq)]
pub enum AdapterAction { Meshtastic(Action), MeshCore(McAction) }
#[derive(Debug,Clone,PartialEq)]
pub struct NormalizedRx { pub transport:&'static str,pub source_id:String,pub destination_id:Option<String>,pub channel_id:String,pub payload:Vec<u8>,pub rssi_dbm:Option<i16>,pub snr_cdb:Option<i16>,pub received_at_ms:u64 }
#[derive(Debug,Clone,PartialEq,Eq)]
pub enum AdapterSendError { NotReady,TooLarge,InvalidDestination,Unsupported,StackRejected }

pub struct MeshtasticBleAdapter { link:NodeLink,channel_label:String,interface_id:u32,preset:String }
impl MeshtasticBleAdapter {
 pub fn new(interface_id:u32,config:Config,id_seed:u32,channel_label:String,preset:String)->Self{
  Self{link:NodeLink::new(config,id_seed),channel_label,interface_id,preset}
 }
 pub fn connected(&mut self){self.link.connected()}
 pub fn mtu_set(&mut self){self.link.mtu_set()}
 pub fn from_radio(&mut self,bytes:&[u8]){self.link.from_radio(bytes)}
 pub fn from_num(&mut self,n:u32){self.link.from_num(n)}
 pub fn disconnected(&mut self){self.link.disconnected()}
 pub fn state(&self)->State{self.link.state()}
 pub fn next_action(&mut self)->Option<Action>{self.link.pop_action()}
 pub fn send_broadcast(&mut self,payload:&[u8])->Result<u32,AdapterSendError>{self.link.send(payload).map_err(map_meshtastic_error)}
 pub fn send_node(&mut self,node_num:u32,payload:&[u8])->Result<u32,AdapterSendError>{self.link.send_to(node_num,payload).map_err(map_meshtastic_error)}
 pub fn drain_rx(&mut self,now_ms:u64)->Vec<NormalizedRx>{
  let mut out=Vec::new();while let Some(p)=self.link.pop_rx(){out.push(normalize_meshtastic(p,&self.channel_label,now_ms));}out
 }
}
fn map_meshtastic_error(e:SendError)->AdapterSendError{match e{SendError::NotReady=>AdapterSendError::NotReady,SendError::TooLong=>AdapterSendError::TooLarge}}
fn normalize_meshtastic(p:RxPacket,channel:&str,now:u64)->NormalizedRx{NormalizedRx{transport:"meshtastic",source_id:format!("{:08x}",p.from),destination_id:Some(format!("{:08x}",p.to)),channel_id:channel.to_string(),payload:p.payload,rssi_dbm:None,snr_cdb:None,received_at_ms:now}}

pub struct MeshCoreAdapterConfig{pub interface_id:u32,pub app_name:String,pub channel_index:u8,pub channel_name:String,pub channel_secret:Option<[u8;16]>,pub data_type:u16,pub channel_label:String,pub preset:String}
pub struct MeshCoreBleAdapter { link:McLink,channel_label:String,channel_id:String,interface_id:u32,preset:String }
impl MeshCoreBleAdapter {
 pub fn new(c:MeshCoreAdapterConfig)->Result<Self,crate::venice::meshcore::McConfigError>{
  let channel_id=format!("{}:{}",c.channel_label,c.channel_index);Ok(Self{link:McLink::new(McConfig{app_name:c.app_name,channel_idx:c.channel_index,channel_name:c.channel_name,channel_secret:c.channel_secret,data_type:c.data_type})?,channel_label:c.channel_label,channel_id,interface_id:c.interface_id,preset:c.preset})
 }
 pub fn connected(&mut self){self.link.connected()}
 pub fn mtu_set(&mut self){self.link.mtu_set()}
 pub fn frame(&mut self,bytes:&[u8]){self.link.frame(bytes)}
 pub fn disconnected(&mut self){self.link.disconnected()}
 pub fn state(&self)->McState{self.link.state()}
 pub fn next_action(&mut self)->Option<McAction>{self.link.pop_action()}
 pub fn next_event(&mut self)->Option<McEvent>{self.link.pop_event()}
 /// MeshCore's existing channel-datagram command is flooded. This wrapper does not claim node unicast.
 pub fn send_channel(&mut self,payload:&[u8])->Result<(),AdapterSendError>{self.link.send(payload).map_err(|e|match e{McSendError::NotReady=>AdapterSendError::NotReady,McSendError::TooLong=>AdapterSendError::TooLarge})}
 pub fn take_rx(&mut self,now:u64)->Vec<NormalizedRx>{let mut out=Vec::new();while let Some(e)=self.link.pop_event(){if let McEvent::Rx(rx)=e{out.push(NormalizedRx{transport:"meshcore",source_id:"meshcore-channel".into(),destination_id:None,channel_id:self.channel_id.clone(),payload:rx.payload,rssi_dbm:None,snr_cdb:Some((rx.snr_db*100.0) as i16),received_at_ms:now});}}out}
}

impl PacketBoundary for MeshtasticBleAdapter {
 fn transport_id(&self)->u16{1}
 fn interface_id(&self)->u32{self.interface_id}
 fn max_payload(&self)->usize{crate::venice::node_link::MAX_PAYLOAD}
 fn channel_access_authority(&self)->&'static str{"meshtastic-firmware"}
 fn send(&mut self,destination:&str,channel:&str,payload:&[u8])->Result<String,BoundaryError>{
  if channel!=self.channel_label{return Err(BoundaryError::Unsupported)}
  let id=if destination=="@channel"||destination=="broadcast"{self.send_broadcast(payload)}else{
   let raw=destination.strip_prefix("0x").unwrap_or(destination);
   let node=u32::from_str_radix(raw,16).or_else(|_|destination.parse::<u32>()).map_err(|_|BoundaryError::Unauthorized)?;
   self.send_node(node,payload)
  }.map_err(|e|match e{AdapterSendError::NotReady=>BoundaryError::NotReady,AdapterSendError::TooLarge=>BoundaryError::TooLarge,AdapterSendError::InvalidDestination=>BoundaryError::Unauthorized,AdapterSendError::Unsupported=>BoundaryError::Unsupported,AdapterSendError::StackRejected=>BoundaryError::UnderlyingStack("native stack rejected packet".into())})?;
  Ok(format!("meshtastic-packet-{id}"))
 }
}
impl MeshtasticBleAdapter {
 pub fn capabilities(&self)->AdapterCapabilities{AdapterCapabilities{transport_id:1,interface_id:self.interface_id,channel_access_authority:"meshtastic-firmware".into(),adapter_is_channel_access_owner:false,max_payload_bytes:crate::venice::node_link::MAX_PAYLOAD as u32,provides_link_ack:true,provides_link_retry:true,provides_duplicate_filter:true,provides_fragmentation:false,provides_route_selection:false,provides_rssi_snr:false}}
}
impl PacketBoundary for MeshCoreBleAdapter {
 fn transport_id(&self)->u16{10}
 fn interface_id(&self)->u32{self.interface_id}
 fn max_payload(&self)->usize{crate::venice::meshcore::MAX_DATAGRAM}
 fn channel_access_authority(&self)->&'static str{"meshcore-firmware"}
 fn send(&mut self,destination:&str,channel:&str,payload:&[u8])->Result<String,BoundaryError>{
  if channel!=self.channel_id{return Err(BoundaryError::Unsupported)}
  if destination!="@channel"&&destination!="broadcast"{return Err(BoundaryError::Unsupported)}
  self.send_channel(payload).map_err(|e|match e{AdapterSendError::NotReady=>BoundaryError::NotReady,AdapterSendError::TooLarge=>BoundaryError::TooLarge,AdapterSendError::InvalidDestination=>BoundaryError::Unauthorized,AdapterSendError::Unsupported=>BoundaryError::Unsupported,AdapterSendError::StackRejected=>BoundaryError::UnderlyingStack("native stack rejected packet".into())})?;
  Ok("meshcore-channel-datagram-queued".into())
 }
}
impl MeshCoreBleAdapter {
 pub fn capabilities(&self)->AdapterCapabilities{AdapterCapabilities{transport_id:10,interface_id:self.interface_id,channel_access_authority:"meshcore-firmware".into(),adapter_is_channel_access_owner:false,max_payload_bytes:crate::venice::meshcore::MAX_DATAGRAM as u32,provides_link_ack:false,provides_link_retry:false,provides_duplicate_filter:false,provides_fragmentation:false,provides_route_selection:false,provides_rssi_snr:false}}
}

fn now_ms()->u64{SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64}
fn validate_outbound(r:&OutboundRequest)->Result<(),BoundaryError>{if r.authorization_id.trim().is_empty()||r.expires_at_ms<=now_ms(){return Err(BoundaryError::Unauthorized)}Ok(())}
impl GatewayBoundary for MeshtasticBleAdapter{
 fn capabilities(&self)->AdapterCapabilities{MeshtasticBleAdapter::capabilities(self)}
 fn receive_events(&mut self)->Result<Vec<InboundEvent>,BoundaryError>{
  Ok(self.drain_rx(now_ms()).into_iter().map(|e|InboundEvent{transport_id:1,interface_id:self.interface_id,source_id:e.source_id,destination_id:e.destination_id,channel_id:e.channel_id,channel_label:self.channel_label.clone(),preset:self.preset.clone(),received_at_ms:e.received_at_ms,payload:e.payload,rssi_dbm:e.rssi_dbm,snr_cdb:e.snr_cdb,delivery_receipt:false}).collect())
 }
 fn send_authorized(&mut self,r:OutboundRequest)->Result<String,BoundaryError>{validate_outbound(&r)?;PacketBoundary::send(self,&r.destination_id,&r.channel_id,&r.payload)}
}
impl GatewayBoundary for MeshCoreBleAdapter{
 fn capabilities(&self)->AdapterCapabilities{MeshCoreBleAdapter::capabilities(self)}
 fn receive_events(&mut self)->Result<Vec<InboundEvent>,BoundaryError>{
  Ok(self.take_rx(now_ms()).into_iter().map(|e|InboundEvent{transport_id:10,interface_id:self.interface_id,source_id:e.source_id,destination_id:e.destination_id,channel_id:e.channel_id,channel_label:self.channel_label.clone(),preset:self.preset.clone(),received_at_ms:e.received_at_ms,payload:e.payload,rssi_dbm:e.rssi_dbm,snr_cdb:e.snr_cdb,delivery_receipt:false}).collect())
 }
 fn send_authorized(&mut self,r:OutboundRequest)->Result<String,BoundaryError>{validate_outbound(&r)?;PacketBoundary::send(self,&r.destination_id,&r.channel_id,&r.payload)}
}

#[cfg(test)]mod boundary_tests{
 use super::*;
 #[test]fn meshtastic_implements_common_boundary_and_firmware_mac_owner(){
  let mut a=MeshtasticBleAdapter::new(4,Config{portnum:300,channel:0,hop_limit:3,want_ack:false,config_id:77},1000,"primary".into(),"LONG_FAST".into());
  a.connected();let _=a.next_action();a.mtu_set();let _=a.next_action();let _=a.next_action();a.from_radio(&[0x38,77]);
  let request=OutboundRequest{destination_id:"@channel".into(),channel_id:"primary".into(),payload:b"hello".to_vec(),authorization_id:"gateway-policy".into(),expires_at_ms:u64::MAX};
  assert_eq!(GatewayBoundary::send_authorized(&mut a,request).unwrap(),"meshtastic-packet-1000");
  assert_eq!(a.capabilities().channel_access_authority,"meshtastic-firmware");
 }
 #[test]fn meshcore_common_boundary_rejects_fake_node_unicast(){
  let mut a=MeshCoreBleAdapter::new(MeshCoreAdapterConfig{interface_id:5,app_name:"rlink".into(),channel_index:0,channel_name:"community".into(),channel_secret:None,data_type:0xff42,channel_label:"community".into(),preset:"MESHCORE_CHANNEL".into()}).unwrap();
  assert_eq!(PacketBoundary::send(&mut a,"peer-1","community:0",b"hi"),Err(BoundaryError::Unsupported));
  assert_eq!(PacketBoundary::send(&mut a,"@channel","community:0",b"hi"),Err(BoundaryError::NotReady));
 }
 #[test]fn gateway_boundary_rejects_expired_or_unidentified_send(){
  let mut a=MeshtasticBleAdapter::new(4,Config{portnum:300,channel:0,hop_limit:3,want_ack:false,config_id:77},1000,"primary".into(),"LONG_FAST".into());
  let request=OutboundRequest{destination_id:"@channel".into(),channel_id:"primary".into(),payload:b"hello".to_vec(),authorization_id:"".into(),expires_at_ms:u64::MAX};
  assert_eq!(GatewayBoundary::send_authorized(&mut a,request),Err(BoundaryError::Unauthorized));
 }
}

