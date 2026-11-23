"""Command sequence of the R&S ZNx adapter (recorded, no instrument needed)."""

import numpy as np
import pytest

from calelektra.core.connectors import Connector
from calelektra.core.frequency import FrequencyRange
from calelektra.instruments.base import InstrumentError
from calelektra.instruments.rs_znx import RecordingTransport, RsZnxVna, frequency_segments

POINTS = 5


def make(responses=None) -> tuple[RsZnxVna, RecordingTransport]:
    answers = {
        "CALC1:DATA:STIM?": lambda _c: ",".join(str(x) for x in np.linspace(1e6, 2e6, POINTS)),
        "CALC1:DATA? SDAT": lambda _c: ",".join(["0.5,-0.25"] * POINTS),
    }
    answers.update(responses or {})
    transport = RecordingTransport(answers)
    vna = RsZnxVna(
        "ZNB43",
        None,
        FrequencyRange(100e3, 43.5e9),
        power_range=(-40, 0),
        if_bandwidth_range=(1, 10e6),
        max_points=100001,
        transport=transport,
    )
    vna.connect()
    return vna, transport


def sent(transport: RecordingTransport) -> list[str]:
    return [c for c in transport.commands if c != "SYST:ERR?"]


def test_preset_and_sweep_settings():
    vna, transport = make()
    vna.preset()
    vna.configure_sweep(1e6, 2e6, POINTS, "logaritmico")
    vna.set_if_bandwidth(1e3)
    vna.set_power(-10)
    vna.set_averaging(4)
    commands = sent(transport)
    assert commands[:4] == ["*IDN?", "*CLS", ":FORM ASC", "SYST:DISP:UPD ON"]
    for expected in (
        "*RST;*OPC?",
        "INIT1:CONT OFF",
        "CALC1:PAR:SDEF 'CE_S21','S21'",
        "CALC1:PAR:DEL 'Trc1'",
        "SENS1:SWE:TYPE LOG",
        "SENS1:FREQ:STAR 1000000",
        "SENS1:FREQ:STOP 2000000",
        f"SENS1:SWE:POIN {POINTS}",
        "SENS1:BAND 1000",
        "SOUR1:POW -10",
        "SENS1:AVER:COUN 4",
        "SENS1:SWE:COUN 4",
    ):
        assert expected in commands


def test_uosm_calibration_sequence_and_data():
    vna, transport = make()
    vna.preset()
    vna.configure_sweep(1e6, 2e6, POINTS)
    connectors = {1: Connector.parse("2.92 mm macho"), 2: Connector.parse("2.92 mm macho")}
    vna.begin_calibration("UOSM", (1, 2), connectors, "ZV-Z229")
    for port in (1, 2):
        for standard in ("OPEN", "SHORT", "MATCH"):
            vna.acquire_standard(standard, (port,))
    vna.acquire_standard("UNKNOWN_THROUGH", (1, 2))
    vna.apply_calibration()
    commands = sent(transport)
    for expected in (
        "SENS1:CORR:COLL:SCON1 '2.92 mm',MALE",
        "SENS:CORR:CKIT:SEL '2.92 mm','ZV-Z229';*OPC?",  # without a label: by its name
        "SENS1:CORR:COLL:METH:DEF 'CALELEKTRA',UOSM,1,2",
        "SENS1:CORR:COLL:ACQ:SEL OPEN,1;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL MATC,2;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL UTHR,1,2,OFF,AUTO;*OPC?",
        "SENS1:CORR:COLL:SAVE:SEL;*OPC?",
        "SENS1:CORR:STAT ON",
    ):
        assert expected in commands
    assert vna.calibration_status() == "CAL"
    vna.single_sweep()
    s = vna.read_s_matrix((1, 2))
    assert s.shape == (POINTS, 2, 2) and np.allclose(s, 0.5 - 0.25j)
    assert np.allclose(vna.frequencies(), np.linspace(1e6, 2e6, POINTS))


def test_tosm_as_the_znb43_records_a_manual_calibration():
    """The commands of the SCPI recording of a manual TOSM of the laboratory (ZNB43, 23/11/2026), in its order:
    2,92 mm male ports, the ZN-Z229 kit with label 101471, the standards and the correction switched on."""
    vna, transport = make()
    vna.preset()
    vna.configure_sweep(1e6, 2e6, POINTS)
    port = Connector.parse("NMD 2,92 mm macho")  # the ports of the ZNB43: an NMD is its interface
    start = len(sent(transport))
    vna.begin_calibration("TOSM", (1, 2), {1: port, 2: port}, "ZN-Z229", "2.92 mm", "101471")
    for standard, ports in [("OPEN", (1,)), ("SHORT", (1,)), ("MATCH", (1,)), ("OPEN", (2,)), ("SHORT", (2,)), ("MATCH", (2,)), ("THROUGH", (1, 2))]:
        vna.acquire_standard(standard, ports)
    vna.apply_calibration()
    assert [c for c in sent(transport)[start:] if c != "SENS1:SWE:TIME?"] == [  # without the sweep time, for the waits
        "SENS:CORR:COLL:CHAN:MCTY OFF",  # SENSe:CORRection:COLLect:CHANnels:MCTYpes OFF
        "SENS1:CORR:COLL:CONN:PORT ALL",  # SENSe1:CORRection:COLLect:CONNection:PORTs ALL
        "SENS1:CORR:COLL:CONN:GEND SING",  # SENSe1:CORRection:COLLect:CONNection:GENDers SING
        "SENS1:CORR:COLL:SCON1 '2.92 mm',MALE",  # SENSe1:CORRection:COLLect:SCONnection1 '2.92 mm', MALE
        "SENS1:CORR:COLL:SCON2 '2.92 mm',MALE",
        "SENS1:CORR:COLL:METH:DEF 'CALELEKTRA',TOSM,1,2",  # SENSe1:CORRection:COLLect:METHod:DEFine '1', TOSM, 1, 2
        "SENS:CORR:CKIT:LSEL '2.92 mm','ZN-Z229','101471';*OPC?",  # SENSe:CORRection:CKIT:LSELect '2.92 mm', 'ZN-Z229', '101471'
        "SENS1:CORR:COLL:ACQ:SEL OPEN,1;*OPC?",  # SENSe1:CORRection:COLLect:ACQuire:SELected OPEN, 1
        "SENS1:CORR:COLL:ACQ:SEL SHOR,1;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL MATC,1;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL OPEN,2;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL SHOR,2;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL MATC,2;*OPC?",
        "SENS1:CORR:COLL:ACQ:SEL THR,1,2;*OPC?",  # SENSe1:CORRection:COLLect:ACQuire:SELected THRough, 1, 2
        "SENS1:CORR:COLL:SAVE:SEL;*OPC?",  # SENSe1:CORRection:COLLect:SAVE:SELected
        "SENS1:CORR:STAT ON",  # SENSe1:CORRection:STATe ON
    ]
    # ports of different connector types: each one its own
    vna.begin_calibration("TOSM", (1, 2), {1: Connector.parse("N macho"), 2: Connector.parse("3,5 mm hembra")})
    assert sent(transport)[-5:-1] == [
        "SENS1:CORR:COLL:CONN:PORT SING",
        "SENS1:CORR:COLL:CONN:GEND SING",
        "SENS1:CORR:COLL:SCON1 'N 50 Ohm',MALE",
        "SENS1:CORR:COLL:SCON2 '3.5 mm',FEMALE",
    ]


def test_instrument_errors_are_raised():
    vna, transport = make()
    errors = iter(['-222,"Data out of range"', '0,"No error"'])
    transport.responses["SYST:ERR?"] = lambda _c: next(errors, '0,"No error"')
    with pytest.raises(InstrumentError, match="Data out of range"):
        vna.set_power(-5)
    assert vna.log[-1].error


def test_status_labels():
    for answer, status in (("'CAI'", "CAI"), ("'CAL OFF'", "OFF"), ("''", "NONE")):
        vna, _ = make({"SENS1:CORR:SST?": answer})
        assert vna.calibration_status() == status


def test_limits_are_checked_before_sending():
    vna, transport = make()
    before = len(transport.commands)
    with pytest.raises(InstrumentError):
        vna.configure_sweep(1e3, 1e6, 11)
    with pytest.raises(InstrumentError, match="un solo puerto"):
        vna.begin_calibration("OSM", (1, 2))
    assert len(transport.commands) == before


def test_frequency_list_becomes_a_segmented_sweep():
    frequencies = [1e6, 2e6, 3e6, 4e6, 10e6, 20e6, 30e6, 35e6]
    assert frequency_segments(frequencies) == [(1e6, 4e6, 4), (10e6, 30e6, 3), (35e6, 35e6, 1)]
    vna, transport = make()
    vna.set_if_bandwidth(100)
    vna.set_power(-5)
    vna.configure_frequency_list(frequencies)
    commands = sent(transport)
    start = commands.index("SENS1:SEGM:DEL:ALL")
    assert commands[start + 1 : start + 4] == [
        "SENS1:SEGM1:INS 1000000,4000000,4,-5,0,0,100,AUTO,NORM,AUTO,STEP;*OPC?",
        "SENS1:SEGM2:INS 10000000,30000000,3,-5,0,0,100,AUTO,NORM,AUTO,STEP;*OPC?",
        "SENS1:SEGM3:INS 35000000,35000000,1,-5,0,0,100,AUTO,NORM,AUTO,STEP;*OPC?",
    ]
    assert commands[start + 4 :][:3] == ["SENS1:SEGM:BWID:CONT OFF", "SENS1:SEGM:POW:CONT OFF", "SENS1:SWE:TYPE SEGM"]
    with pytest.raises(InstrumentError):
        vna.configure_frequency_list([10e3, 1e6])  # below the range of the instrument
